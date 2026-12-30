//! Python wrappers for the shared Rust engine. Keep conversion at the boundary.
use pyo3::{exceptions::PyValueError, prelude::*};
use semdio::query::{PipeGraph, Segment, TagIndex};

#[pyclass(frozen, name = "TagIndex")]
pub struct Tags(TagIndex);

#[pymethods]
impl Tags {
    #[new]
    fn new(tags: Vec<String>) -> Self {
        Self(TagIndex::new(tags))
    }

    fn positions(&self, tag: &str) -> Vec<usize> {
        self.0.positions(tag).to_vec()
    }
}

type Steps = (Vec<String>, Vec<String>, Vec<String>);

#[pyclass(frozen, name = "PipeGraph")]
pub struct Network(PipeGraph);

#[pymethods]
impl Network {
    #[new]
    fn new(through: Vec<String>, edges: Vec<(String, String, String, bool)>) -> Self {
        Self(PipeGraph::new(
            through,
            edges
                .into_iter()
                .map(|(id, start, end, uncertain)| Segment {
                    id,
                    start,
                    end,
                    uncertain,
                }),
        ))
    }

    fn path(
        &self,
        start: &str,
        end: &str,
        exclude: Vec<String>,
        include_uncertain: bool,
    ) -> Option<Steps> {
        self.0
            .path(start, end, &exclude, include_uncertain)
            .map(|p| (p.nodes, p.segments, p.uncertain))
    }
}

#[pyfunction]
pub fn transaction(py: Python<'_>, text: String, commands: String) -> PyResult<String> {
    py.detach(move || {
        let run = || -> Result<String, semdio::Error> {
            let plant = semdio::parse_strict(&text)?;
            let cmds = semdio::parse_strict(&commands)?;
            if !cmds.as_array().is_some_and(|a| !a.is_empty()) {
                return Err(semdio::Error::Structure);
            }
            let updated = semdio::drawing::transaction(plant, Some(cmds))?;
            semdio::dump(&updated)
        };
        run().map_err(|e| PyValueError::new_err(e.to_string()))
    })
}

type Reasons = std::collections::BTreeMap<String, std::collections::BTreeSet<String>>;
type ItemRow = (String, String, String, bool, Option<String>);
type LineRow = (String, String, String, String);
#[pyfunction]
pub fn assess_xml(
    items: Vec<ItemRow>,
    lines: Vec<LineRow>,
    open: bool,
) -> (Reasons, Reasons, std::collections::BTreeSet<String>) {
    use semdio::exchange::{assess, Connection, Item};
    let parts: Vec<_> = items
        .into_iter()
        .map(|(id, group, kind, supported, owner)| Item {
            id,
            group,
            kind,
            supported,
            owner,
        })
        .collect();
    let edges: Vec<_> = lines
        .into_iter()
        .map(|(id, start, end, mode)| Connection {
            id,
            start,
            end,
            mode,
        })
        .collect();
    let report = assess(&parts, &edges, open);
    (report.blocked_items, report.blocked_lines, report.open)
}

type FieldRow = (Vec<String>, Option<String>, Option<String>);

#[pyfunction]
pub fn review_revision(
    py: Python<'_>,
    before: String,
    after: String,
) -> PyResult<(String, Vec<FieldRow>)> {
    py.detach(move || {
        let run = || -> Result<_, semdio::Error> {
            let a = semdio::parse_strict(&before)?;
            let b = semdio::parse_strict(&after)?;
            let report = semdio::revision::review(&a, &b)?;
            Ok((
                semdio::dump(&report.tables.to_value())?,
                report
                    .fields
                    .into_iter()
                    .map(|c| (c.path, c.before_json, c.after_json))
                    .collect(),
            ))
        };
        run().map_err(|e| PyValueError::new_err(e.to_string()))
    })
}

#[pyfunction]
pub fn layout_slots(
    ids: Vec<String>,
    links: Vec<(String, String)>,
) -> std::collections::BTreeMap<String, (usize, usize)> {
    semdio::layout::slots(&ids, &links)
}

#[pyfunction]
pub fn stencil_means(
    tile: &[u8],
    origins: Vec<usize>,
    groups: Vec<Vec<i32>>,
) -> PyResult<Vec<Vec<u8>>> {
    if origins
        .len()
        .saturating_mul(groups.iter().map(Vec::len).sum::<usize>())
        > 4_000_000
    {
        return Err(PyValueError::new_err("Too many stencil samples"));
    }
    semdio::stencil::means(tile, &origins, &groups)
        .ok_or_else(|| PyValueError::new_err("Invalid stencil samples"))
}
