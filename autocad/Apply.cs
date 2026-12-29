using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Semdio;

internal sealed record Cell(string Id, string Handle, bool Overlay, string Before, string After);
internal sealed record Decision(string Id, string Base, string Cad, string Agent, string Side);
internal sealed record Plan(int Version, string Snapshot, string Baseline, string Request, Cell[] Cells, string[] Before, string[] After, Decision[] Decisions)
{
    internal static Plan Parse(string json, byte[] snapshot)
    {
        var plan = JsonSerializer.Deserialize<Plan>(json, new JsonSerializerOptions
        {
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
        });
        if (plan is null || plan.Version != 2 || plan.Decisions is null ||
            plan.Baseline is not { Length: 64 } || plan.Request is not { Length: 64 } ||
            !String.Equals(plan.Snapshot, Convert.ToHexString(SHA256.HashData(snapshot)), StringComparison.OrdinalIgnoreCase) ||
            plan.Cells is not { Length: > 0 } || plan.Before is not { Length: > 0 } ||
            plan.After is not { Length: > 0 } || plan.Before.SequenceEqual(plan.After))
            throw new InvalidDataException("Invalid plan or stale drawing.");
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var cell in plan.Cells)
        {
            if (String.IsNullOrEmpty(cell.Id) || String.IsNullOrEmpty(cell.Handle) ||
                !seen.Add(cell.Handle) || String.IsNullOrEmpty(cell.Before) || String.IsNullOrEmpty(cell.After))
                throw new InvalidDataException("Invalid or duplicate binding.");
        }
        var reviewed = new Dictionary<string, Decision>();
        foreach (var d in plan.Decisions)
            if (String.IsNullOrEmpty(d.Id) || !reviewed.TryAdd(d.Id, d) ||
                d.Side is not ("cad" or "agent") || String.IsNullOrEmpty(d.Agent) ||
                d.Cad == d.Base || d.Cad == d.Agent)
                throw new InvalidDataException("Invalid conflict decision.");
        foreach (var group in plan.Cells.GroupBy(c => c.Id))
        {
            var labels = group.Where(c => !c.Overlay).ToArray();
            var overlays = group.Where(c => c.Overlay).ToArray();
            if (overlays.Length != 1 || labels.Length > 2)
                throw new InvalidDataException("Unexpected label bindings.");
            var overlay = overlays[0];
            if (labels.Length == 0) continue; // Derived nozzle.
            var cad = String.Join(" ", labels.Select(c => c.Before));
            if (String.Join(" ", labels.Select(c => c.After)) != overlay.After)
                throw new InvalidDataException("Tag and overlay disagree.");
            if (reviewed.Remove(group.Key, out var decision))
            {
                if (decision.Base != overlay.Before || decision.Cad != cad ||
                    (decision.Side == "cad" ? decision.Cad : decision.Agent) != overlay.After)
                    throw new InvalidDataException("Decision does not match the proposed edits.");
            }
            else if (cad != overlay.Before && cad != overlay.After)
                throw new InvalidDataException("Overwriting a CAD change requires review.");
        }
        if (reviewed.Count != 0) throw new InvalidDataException("Stale conflict decision.");
        return plan;
    }

    internal void CheckSameEdits(Plan other)
    {
        if (Baseline != other.Baseline || Request != other.Request ||
            !Decisions.SequenceEqual(other.Decisions) || !Cells.SequenceEqual(other.Cells) || !Before.SequenceEqual(other.Before) ||
            !After.SequenceEqual(other.After))
            throw new InvalidDataException("Drawing or proposal changed during review.");
    }

    // The caller owns the document lock. Disposal without commit rolls back all writes.
    internal void Apply(Func<IEdit> begin)
    {
        using var tx = begin();
        void Verify(bool revised)
        {
            if (!tx.Record().SequenceEqual(revised ? After : Before))
                throw new InvalidDataException("Embedded model mismatch.");
            foreach (var cell in Cells)
                if (tx.Text(cell) != (revised ? cell.After : cell.Before))
                    throw new InvalidDataException($"Tag mismatch on {cell.Handle}.");
        }
        Verify(false);
        foreach (var cell in Cells)
            if (cell.After != cell.Before) tx.SetText(cell);
        tx.SetRecord(After);
        Verify(true);
        tx.Commit();
    }
}

internal interface IEdit : IDisposable
{
    string[] Record();
    string Text(Cell cell);
    void SetText(Cell cell);
    void SetRecord(string[] chunks);
    void Commit();
}
