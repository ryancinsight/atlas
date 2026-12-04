use std::cmp::Ordering;

pub(super) enum Alignment<T> {
    Left(T),
    Right(T),
    Both(T, T),
}

/// Join two sorted streams with one item of lookahead from each stream.
pub(super) fn align<T>(
    left: impl IntoIterator<Item = T>,
    right: impl IntoIterator<Item = T>,
    mut compare: impl FnMut(&T, &T) -> Ordering,
) -> impl Iterator<Item = Alignment<T>> {
    let mut left = left.into_iter().peekable();
    let mut right = right.into_iter().peekable();
    std::iter::from_fn(move || match (left.peek(), right.peek()) {
        (Some(a), Some(b)) => match compare(a, b) {
            Ordering::Less => left.next().map(Alignment::Left),
            Ordering::Greater => right.next().map(Alignment::Right),
            Ordering::Equal => Some(Alignment::Both(left.next()?, right.next()?)),
        },
        (Some(_), None) => left.next().map(Alignment::Left),
        (None, Some(_)) => right.next().map(Alignment::Right),
        (None, None) => None,
    })
}
