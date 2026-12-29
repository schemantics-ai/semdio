using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.Runtime;
using App = Autodesk.AutoCAD.ApplicationServices.Core.Application;

namespace Semdio;

internal sealed class NativeEdit(Database db) : IEdit
{
    private const string Key = "SEMDIO_RC3";
    private readonly Transaction tx = db.TransactionManager.StartTransaction();

    private Xrecord RecordObject(OpenMode mode)
    {
        var root = (DBDictionary)tx.GetObject(db.NamedObjectsDictionaryId, OpenMode.ForRead);
        return (Xrecord)tx.GetObject(root.GetAt(Key), mode);
    }

    public string[] Record()
    {
        using var buffer = RecordObject(OpenMode.ForRead).Data;
        return buffer.AsArray().Select(t => t.TypeCode == 1 && t.Value is string s
            ? s : throw new InvalidDataException("Unexpected RC3 record format.")).ToArray();
    }

    public void SetRecord(string[] chunks)
    {
        using var buffer = new ResultBuffer(chunks.Select(s => new TypedValue(1, s)).ToArray());
        RecordObject(OpenMode.ForWrite).Data = buffer;
    }

    private DBText Resolve(Cell cell, OpenMode mode)
    {
        var handle = new Handle(long.Parse(cell.Handle, NumberStyles.HexNumber, CultureInfo.InvariantCulture));
        var id = db.GetObjectId(false, handle, 0);
        var text = (DBText)tx.GetObject(id, mode);
        if (text.HasFields || text.IsAProxy || text.Handle != handle)
            throw new InvalidDataException("Unsupported field, proxy or remapped handle.");
        DBObject owner = text;
        if (cell.Overlay)
        {
            if (text is not AttributeReference attr || attr.Tag != "TAG" || attr.IsMTextAttribute)
                throw new InvalidDataException("Missing TAG attribute.");
            var block = (BlockReference)tx.GetObject(text.OwnerId, OpenMode.ForRead);
            if (block.Name != Key) throw new InvalidDataException("Unexpected overlay.");
            owner = block;
        }
        else if (text.GetType() != typeof(DBText))
            throw new InvalidDataException("Expected TEXT.");
        using var data = owner.GetXDataForApplication(Key);
        var fields = data?.AsArray();
        if (fields is not { Length: >= 2 } || fields[0].TypeCode != 1001 ||
            !Equals(fields[0].Value, Key) || fields[1].TypeCode != 1000 || !Equals(fields[1].Value, cell.Id))
            throw new InvalidDataException("Stale occurrence binding.");
        return text;
    }

    public string Text(Cell cell) => Resolve(cell, OpenMode.ForRead).TextString;
    public void SetText(Cell cell) => Resolve(cell, OpenMode.ForWrite).TextString = cell.After;
    public void Commit() => tx.Commit();
    public void Dispose() => tx.Dispose();
}

public sealed class Commands
{
    private static Plan Compute(string baseline, string snapshot, string request)
    {
        var python = Environment.GetEnvironmentVariable("SEMDIO_PYTHON");
        if (python == null || !Path.IsPathFullyQualified(python) || !File.Exists(python))
            throw new InvalidOperationException("Set SEMDIO_PYTHON to an absolute python.exe path.");
        var start = new ProcessStartInfo(python)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            WorkingDirectory = Path.GetDirectoryName(snapshot)!,
        };
        foreach (var arg in new[] { "-I", "-c", "from semdio.autocad import run; run()", baseline, snapshot, request })
            start.ArgumentList.Add(arg);
        var expected = File.ReadAllBytes(snapshot);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Planner could not start.");
        var output = process.StandardOutput.ReadToEndAsync();
        var error = process.StandardError.ReadToEndAsync();
        if (!process.WaitForExit(120000))
        {
            process.Kill(true);
            throw new TimeoutException("Planner timed out.");
        }
        if (process.ExitCode != 0)
            throw new InvalidDataException(error.Result.Trim().Split('\n').Last());
        return Plan.Parse(output.Result, expected);
    }

    [CommandMethod("SEMDIOBASE", CommandFlags.Modal)]
    public void Baseline()
    {
        var doc = App.DocumentManager.MdiActiveDocument;
        var ed = doc.Editor;
        var target = ed.GetFileNameForSave(new PromptSaveFileOptions("New reviewed baseline") { Filter = "DXF|*.dxf" });
        if (target.Status != PromptStatus.OK) return;
        var dir = Directory.CreateTempSubdirectory("semdio-");
        try
        {
            using var guard = doc.LockDocument();
            var snapshot = Path.Combine(dir.FullName, "base.dxf");
            doc.Database.DxfOut(snapshot, 16, false);
            File.Copy(snapshot, target.StringResult, false);
            ed.WriteMessage("\nBaseline exported.");
        }
        catch (System.Exception ex) { ed.WriteMessage("\nExport failed: " + ex.Message); }
        finally { dir.Delete(true); }
    }

    [CommandMethod("SEMDIOAPPLY", CommandFlags.Modal)]
    public void Apply()
    {
        var doc = App.DocumentManager.MdiActiveDocument;
        var ed = doc.Editor;
        var baseline = ed.GetFileNameForOpen(new PromptOpenFileOptions("Reviewed baseline") { Filter = "DXF|*.dxf" });
        if (baseline.Status != PromptStatus.OK) return;
        var request = ed.GetFileNameForOpen(new PromptOpenFileOptions("Tag proposal") { Filter = "JSON|*.json" });
        if (request.Status != PromptStatus.OK) return;
        var dir = Directory.CreateTempSubdirectory("semdio-");
        try
        {
            using var guard = doc.LockDocument();
            var snapshot = Path.Combine(dir.FullName, "current.dxf");
            doc.Database.DxfOut(snapshot, 16, false);
            var plan = Compute(baseline.StringResult, snapshot, request.StringResult);
            foreach (var d in plan.Decisions)
                ed.WriteMessage($"\nConflict {d.Id}: base {d.Base}, CAD {d.Cad}, agent {d.Agent}. Keep {d.Side}.");
            foreach (var cell in plan.Cells.Where(c => c.Overlay && c.Before != c.After))
                ed.WriteMessage($"\n{cell.Id}: {cell.Before} -> {cell.After}");
            var confirm = ed.GetKeywords(new PromptKeywordOptions("\nCommit these tag edits? [Yes/No] <No>: ", "Yes No"));
            if (confirm.Status != PromptStatus.OK || confirm.StringResult != "Yes") return;
            // A prompt can run transparent commands. Re-check geometry and bindings under lock.
            var recheck = Path.Combine(dir.FullName, "recheck.dxf");
            doc.Database.DxfOut(recheck, 16, false);
            var final = Compute(baseline.StringResult, recheck, request.StringResult);
            plan.CheckSameEdits(final);
            final.Apply(() => new NativeEdit(doc.Database));
            ed.WriteMessage("\nChanges committed in memory. Review before saving.");
        }
        catch (System.Exception ex) { ed.WriteMessage("\nSemdio: " + ex.Message); }
        finally { dir.Delete(true); }
    }
}
