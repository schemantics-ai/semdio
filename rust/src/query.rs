//! Immutable indexes over a single drawing snapshot. Endpoints on equipment
//! must first be resolved to their owners. Do not pass mounts or signals.
use std::collections::{BTreeMap, BTreeSet, HashMap, VecDeque};

/// Look up all occurrence positions for a display tag, in source order.
#[derive(Debug, Default)]
pub struct TagIndex(HashMap<String, Vec<usize>>);

impl TagIndex {
    pub fn new(tags: impl IntoIterator<Item = String>) -> Self {
        let mut index = Self::default();
        for (i, tag) in tags.into_iter().enumerate() {
            index.0.entry(tag).or_default().push(i);
        }
        index
    }

    pub fn positions(&self, tag: &str) -> &[usize] {
        self.0.get(tag).map_or(&[], Vec::as_slice)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Segment {
    pub id: String,
    pub start: String,
    pub end: String,
    pub uncertain: bool,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Path {
    pub nodes: Vec<String>,
    pub segments: Vec<String>,
    pub uncertain: Vec<String>,
}

/// Undirected pipe incidence. A node is traversable only if explicitly listed.
#[derive(Debug)]
pub struct PipeGraph {
    through: BTreeSet<String>,
    edges: BTreeMap<String, Vec<(String, bool, String)>>,
}

impl PipeGraph {
    pub fn new(
        through: impl IntoIterator<Item = String>,
        pipes: impl IntoIterator<Item = Segment>,
    ) -> Self {
        let mut edges = BTreeMap::<String, Vec<_>>::new();
        for Segment {
            id,
            start,
            end,
            uncertain,
        } in pipes
        {
            edges
                .entry(start.clone())
                .or_default()
                .push((end.clone(), uncertain, id.clone()));
            edges.entry(end).or_default().push((start, uncertain, id));
        }
        // Stable neighbor order, preferring a known parallel edge over a candidate.
        for list in edges.values_mut() {
            list.sort_unstable();
        }
        Self {
            through: through.into_iter().collect(),
            edges,
        }
    }

    pub fn path(
        &self,
        start: &str,
        end: &str,
        exclude: &[String],
        include_uncertain: bool,
    ) -> Option<Path> {
        let blocked: BTreeSet<&str> = exclude.iter().map(String::as_str).collect();
        if blocked.contains(start) || blocked.contains(end) {
            return None;
        }
        let mut queue = VecDeque::from([start]);
        let mut prev: HashMap<&str, (&str, bool, &str)> = HashMap::new();
        while let Some(node) = queue.pop_front() {
            if node == end {
                let mut nodes = vec![node.to_owned()];
                let mut segments = Vec::new();
                let mut uncertain = Vec::new();
                let mut cur = node;
                while let Some(&(parent, candidate, id)) = prev.get(cur) {
                    if candidate {
                        uncertain.push(id.to_owned());
                    }
                    segments.push(id.to_owned());
                    nodes.push(parent.to_owned());
                    cur = parent;
                }
                nodes.reverse();
                segments.reverse();
                uncertain.reverse();
                return Some(Path {
                    nodes,
                    segments,
                    uncertain,
                });
            }
            if node != start && !self.through.contains(node) {
                continue;
            }
            for (next, candidate, id) in self.edges.get(node).into_iter().flatten() {
                if (*candidate && !include_uncertain)
                    || next == start
                    || blocked.contains(next.as_str())
                    || prev.contains_key(next.as_str())
                {
                    continue;
                }
                prev.insert(next, (node, *candidate, id));
                queue.push_back(next);
            }
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn repeated_tags() {
        let index = TagIndex::new(["T", "V", "T"].map(String::from));
        assert_eq!(index.positions("T"), &[0, 2]);
        assert!(index.positions("missing").is_empty());
    }
    #[test]
    fn uncertainty_exclusions_and_stops() {
        let edges = [
            ("a", "b", "2", true),
            ("a", "b", "3", false),
            ("b", "c", "1", true),
            ("c", "d", "4", false),
        ];
        let graph = PipeGraph::new(
            ["b".to_string()],
            edges.map(|(a, b, k, u)| Segment {
                start: a.into(),
                end: b.into(),
                id: k.into(),
                uncertain: u,
            }),
        );
        assert!(graph.path("a", "c", &[], false).is_none());
        let trace = graph.path("a", "c", &[], true).unwrap();
        assert_eq!(trace.nodes, ["a", "b", "c"]);
        assert_eq!(trace.segments, ["3", "1"]);
        assert_eq!(trace.uncertain, ["1"]);
        assert!(graph.path("a", "d", &[], true).is_none());
        assert!(graph.path("c", "a", &["b".into()], true).is_none());
        assert!(graph.path("c", "a", &["c".into()], true).is_none());
    }
}
