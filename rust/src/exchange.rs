//! Endpoint and ownership rules for the single-sheet XML projections.
//! Group and kind mapping tables belong to the serializers. The same topology
//! checks apply to both profiles regardless of their class vocabulary.
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug)]
pub struct Item {
    pub id: String,
    pub group: String,
    pub kind: String,
    pub supported: bool,
    pub owner: Option<String>,
}

#[derive(Debug)]
pub struct Connection {
    pub id: String,
    pub start: String,
    pub end: String,
    pub mode: String,
}

#[derive(Default, Debug, PartialEq, Eq)]
pub struct Assessment {
    pub blocked_items: BTreeMap<String, BTreeSet<String>>,
    pub blocked_lines: BTreeMap<String, BTreeSet<String>>,
    pub open: BTreeSet<String>,
}

/// Evaluate already validated drawing records. Opening a boundary requires a
/// single pipe with a non-boundary peer. Never infer flow from endpoint order.
pub fn assess(items: &[Item], lines: &[Connection], open_boundaries: bool) -> Assessment {
    let groups: BTreeMap<_, _> = items.iter().map(|i| (&i.id, i.group.as_str())).collect();
    let mut counts = BTreeMap::new();
    let mut out = Assessment::default();
    for line in lines {
        for id in [&line.start, &line.end] {
            *counts.entry(id).or_insert(0usize) += 1;
        }
    }
    for line in lines {
        if line.mode != "pipe" {
            out.blocked_lines
                .entry(line.id.clone())
                .or_default()
                .insert(format!("mode:{}", line.mode));
            continue;
        }
        for (id, peer) in [(&line.start, &line.end), (&line.end, &line.start)] {
            let group = groups.get(id).copied().unwrap_or("unknown");
            if group == "boundary"
                && open_boundaries
                && counts[id] == 1
                && matches!(groups.get(peer), Some(&"valve" | &"fitting" | &"nozzle"))
            {
                out.open.insert(id.clone());
            }
            if matches!(group, "equipment" | "instrument" | "unknown") {
                out.blocked_lines
                    .entry(line.id.clone())
                    .or_default()
                    .insert(format!("endpoint:{group}"));
            }
        }
    }
    for item in items {
        let reason = if out.open.contains(&item.id) {
            continue;
        } else if !item.supported {
            format!("{}:{}", item.group, item.kind)
        } else if item.group == "nozzle"
            && item.owner.as_ref().and_then(|id| groups.get(id)).copied() != Some("equipment")
        {
            "nozzle:owner".into()
        } else if matches!(item.group.as_str(), "valve" | "fitting")
            && !counts.contains_key(&item.id)
        {
            format!("isolated:{}", item.group)
        } else {
            continue;
        };
        out.blocked_items
            .entry(item.id.clone())
            .or_default()
            .insert(reason);
    }
    for line in lines {
        for id in [&line.start, &line.end] {
            if out.blocked_items.contains_key(id) {
                out.blocked_lines
                    .entry(line.id.clone())
                    .or_default()
                    .insert(format!("blocked_endpoint:{id}"));
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn require_one_unambiguous_pipe() {
        let items =
            [("v", "valve", true), ("b", "boundary", false)].map(|(id, group, supported)| Item {
                id: id.into(),
                group: group.into(),
                kind: "coupling".into(),
                supported,
                owner: None,
            });
        let lines = ["a", "b"].map(|id| Connection {
            id: id.into(),
            start: "v".into(),
            end: "b".into(),
            mode: "pipe".into(),
        });
        let strict = assess(&items, &lines[..1], false);
        assert!(strict.blocked_lines["a"].contains("blocked_endpoint:b"));
        let partial = assess(&items, &lines[..1], true);
        assert!(partial.open.contains("b") && partial.blocked_lines.is_empty());
        assert!(assess(&items, &lines, true).open.is_empty());
    }
}
