using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Semdio;

var snapshot = File.ReadAllBytes(args[0]);
var json = File.ReadAllText(args[1]);
var plan = Plan.Parse(json, snapshot);
var changed = plan.Cells.Last(x => x.Before != x.After);
void Reject(Action test)
{
    try { test(); }
    catch (InvalidDataException) { return; }
    throw new Exception("Expected rejection.");
}
Reject(() => Plan.Parse(json, Array.Empty<byte>()));
Reject(() => Plan.Parse(JsonSerializer.Serialize(plan with { Cells = [changed, changed] }), snapshot));
Reject(() => plan.CheckSameEdits(plan with { Cells = [changed with { After = "STALE" }] }));
plan.CheckSameEdits(Plan.Parse(json, snapshot));
foreach (var fault in new[] { "stale-tag", "stale-model", "mid-write", "record", "readback", "none" })
{
    var edit = new Trial(plan, fault, changed);
    if (fault == "none") plan.Apply(() => edit);
    else Reject(() => plan.Apply(() => edit));
    if (!edit.Disposed || edit.Committed != (fault == "none"))
        throw new Exception("Wrong transaction outcome.");
    if (!edit.PersistedMatches(fault == "none"))
        throw new Exception("Unexpected durable state.");
    if (fault.StartsWith("stale") && edit.Writes != 0)
        throw new Exception("Wrote before preflight.");
}
Console.WriteLine($"Verified {plan.Cells.Length} expected fields, commit, stale state and failure paths.");

sealed class Trial(Plan plan, string fault, Cell changed) : IEdit
{
    private readonly Dictionary<string, string> values = plan.Cells.ToDictionary(c => c.Handle, c => c.Before);
    private string[] record = plan.Before;
    private Dictionary<string, string> durable = plan.Cells.ToDictionary(c => c.Handle, c => c.Before);
    private string[] durableRecord = plan.Before;
    public bool PersistedMatches(bool applied) =>
        plan.Cells.All(c => durable[c.Handle] == (applied ? c.After : c.Before)) &&
        durableRecord.SequenceEqual(applied ? plan.After : plan.Before);
    public bool Disposed;
    public bool Committed;
    public int Writes;

    public string[] Record() => fault == "stale-model" ? [] : record;
    public string Text(Cell c) => c == changed &&
        (fault == "stale-tag" || fault == "readback" && Writes > 0) ? "unexpected" : values[c.Handle];
    public void SetText(Cell c)
    {
        ++Writes;
        if (fault == "mid-write" && c == changed) throw new InvalidDataException();
        values[c.Handle] = c.After;
    }
    public void SetRecord(string[] chunks)
    {
        if (fault == "record") throw new InvalidDataException();
        record = chunks;
    }
    public void Commit()
    {
        durable = new Dictionary<string, string>(values);
        durableRecord = record;
        Committed = true;
    }
    public void Dispose() => Disposed = true;
}
