using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Semdio;

internal sealed record Cell(string Id, string Handle, bool Overlay, string Before, string After);
internal sealed record Plan(int Version, string Snapshot, Cell[] Cells, string[] Before, string[] After)
{
    internal static Plan Parse(string json, byte[] snapshot)
    {
        var plan = JsonSerializer.Deserialize<Plan>(json, new JsonSerializerOptions
        {
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
        });
        if (plan is null || plan.Version != 1 ||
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
        return plan;
    }

    internal void CheckSameEdits(Plan other)
    {
        if (!Cells.SequenceEqual(other.Cells) || !Before.SequenceEqual(other.Before) ||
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
