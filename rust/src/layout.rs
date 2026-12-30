//! Deterministic grid slots for explicitly unplaced draft symbols.
//! Links influence layout only. They do not assert process flow.
use std::collections::{BTreeMap, BTreeSet, VecDeque};

/// Place each connected component in its own band. Prefer a source as
/// the root and break cycles by ID. Neighbors in one BFS layer stack vertically.
/// Links to anchored objects do not join otherwise independent draft components.
pub fn slots(ids: &[String], links: &[(String, String)]) -> BTreeMap<String, (usize, usize)> {
    let mut neighbors: BTreeMap<&str, BTreeSet<&str>> = ids
        .iter()
        .map(|id| (id.as_str(), BTreeSet::new()))
        .collect();
    let mut targets = BTreeSet::new();
    for (a, b) in links {
        if neighbors.contains_key(a.as_str()) && neighbors.contains_key(b.as_str()) {
            neighbors.get_mut(a.as_str()).unwrap().insert(b);
            neighbors.get_mut(b.as_str()).unwrap().insert(a);
            targets.insert(b.as_str());
        }
    }
    let mut roots: Vec<_> = neighbors.keys().copied().collect();
    roots.sort_by_key(|k| targets.contains(k));
    let mut seen = BTreeSet::new();
    let mut result = BTreeMap::new();
    let mut row = 0;
    for root in roots {
        if !seen.insert(root) {
            continue;
        }
        let mut todo = VecDeque::from([(root, 0)]);
        let mut columns = BTreeMap::new();
        let mut next = row;
        while let Some((current, col)) = todo.pop_front() {
            let y = columns.entry(col).or_insert(row);
            result.insert(current.to_owned(), (col, *y));
            *y += 1;
            next = next.max(*y);
            for &key in &neighbors[current] {
                if seen.insert(key) {
                    todo.push_back((key, col + 1));
                }
            }
        }
        row = next;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stable_sources_branches_and_cycles() {
        let mut ids = ["z", "b", "a", "c", "d"].map(String::from);
        let links = [
            ("z", "b"),
            ("z", "a"),
            ("c", "d"),
            ("d", "c"),
            ("anchor", "c"),
        ]
        .map(|(a, b)| (a.into(), b.into()));
        let result = slots(&ids, &links);
        assert_eq!(result["z"], (0, 0));
        assert_eq!(result["a"], (1, 0));
        assert_eq!(result["b"], (1, 1));
        assert_eq!(result["c"], (0, 2));
        assert_eq!(result["d"], (1, 2));
        ids.reverse();
        assert_eq!(result, slots(&ids, &links));
    }
}
