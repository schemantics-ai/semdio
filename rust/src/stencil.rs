//! Integer grayscale sampling for local drawing evidence.
//! Callers own the symbol vocabulary and decide which matches require review.

/// Compute per-group mean intensities at each proposed origin. Offsets and
/// origins are flat indices into a caller-bounded tile. Reject out-of-range
/// samples and empty groups rather than clipping near a tile boundary.
pub fn means(tile: &[u8], origins: &[usize], groups: &[Vec<i32>]) -> Option<Vec<Vec<u8>>> {
    let lo = *origins.iter().min()?;
    let hi = *origins.iter().max()?;
    if groups.is_empty()
        || groups.iter().any(|g| {
            g.is_empty()
                || g.iter().any(|&offset| {
                    lo.checked_add_signed(offset as isize).is_none()
                        || hi
                            .checked_add_signed(offset as isize)
                            .is_none_or(|v| v >= tile.len())
                })
        })
    {
        return None;
    }
    Some(
        origins
            .iter()
            .map(|&origin| {
                groups
                    .iter()
                    .map(|group| {
                        let total: u64 = group
                            .iter()
                            .map(|&offset| {
                                u64::from(tile[origin.wrapping_add_signed(offset as isize)])
                            })
                            .sum();
                        (total / group.len() as u64) as u8
                    })
                    .collect()
            })
            .collect(),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn checks_extremes_and_floors_means() {
        let offsets = [vec![-1, 1], vec![0]];
        let tile = [0, 4, 7, 12];
        assert_eq!(
            means(&tile, &[2, 1], &offsets),
            Some(vec![vec![8, 7], vec![3, 4]])
        );
        for bad in [vec![], vec![0], vec![3], vec![usize::MAX]] {
            assert!(means(&tile, &bad, &offsets).is_none());
        }
        assert!(means(&tile, &[1], &[vec![]]).is_none());
    }
}
