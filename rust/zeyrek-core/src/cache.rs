//! A cache of at most `capacity` values by their words. When it's full, a new word
//! takes the place of one that wasn't used since the cache last passed over it, so
//! the words a text repeats stay.
//!
//! This is the clock, or second chance, policy: the words are in a ring, each with a
//! mark that a lookup sets. To make room, a hand goes around the ring, clears the
//! marks it finds, and stops at the first word without one. It keeps about as many
//! words in use as dropping the least recently used one does, and a lookup only sets
//! a mark, so lookups can share a read lock.

use std::sync::atomic::{AtomicBool, Ordering};

use rustc_hash::FxHashMap;

struct Entry<V> {
    key: String,
    value: V,
    /// Whether the word was looked up since the hand last passed it.
    used: AtomicBool,
}

pub(crate) struct Cache<V> {
    capacity: usize,
    slots: FxHashMap<String, usize>,
    entries: Vec<Entry<V>>,
    /// The entry the next search for room starts at.
    hand: usize,
}

impl<V: Clone> Cache<V> {
    pub(crate) fn new(capacity: usize) -> Cache<V> {
        Cache {
            capacity,
            slots: FxHashMap::default(),
            entries: Vec::new(),
            hand: 0,
        }
    }

    /// The value of a word, which it marks as used.
    pub(crate) fn get(&self, key: &str) -> Option<V> {
        let entry = &self.entries[*self.slots.get(key)?];
        entry.used.store(true, Ordering::Relaxed);
        Some(entry.value.clone())
    }

    /// Adds a value. When the cache is full, it takes the place of the first word
    /// from the hand on that wasn't used since the hand last passed it.
    pub(crate) fn insert(&mut self, key: String, value: V) {
        if self.capacity == 0 {
            return;
        }
        if let Some(&slot) = self.slots.get(&key) {
            self.entries[slot].value = value;
            return;
        }
        let used = AtomicBool::new(false);
        if self.entries.len() < self.capacity {
            self.slots.insert(key.clone(), self.entries.len());
            self.entries.push(Entry { key, value, used });
            return;
        }
        while self.entries[self.hand].used.swap(false, Ordering::Relaxed) {
            self.hand = (self.hand + 1) % self.capacity;
        }
        let slot = self.hand;
        self.hand = (self.hand + 1) % self.capacity;
        self.slots.remove(&self.entries[slot].key);
        self.slots.insert(key.clone(), slot);
        self.entries[slot] = Entry { key, value, used };
    }

    pub(crate) fn clear(&mut self) {
        self.slots.clear();
        self.entries.clear();
        self.hand = 0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cache(capacity: usize, words: &[&str]) -> Cache<usize> {
        let mut cache = Cache::new(capacity);
        for (value, word) in words.iter().enumerate() {
            cache.insert((*word).to_owned(), value);
        }
        cache
    }

    #[test]
    fn a_new_word_takes_the_place_of_one_that_was_not_used() {
        let mut cache = cache(3, &["a", "b", "c"]);
        assert_eq!(cache.get("a"), Some(0));
        cache.insert("d".to_owned(), 3);
        assert_eq!(cache.get("b"), None);
        assert_eq!(
            (cache.get("a"), cache.get("c"), cache.get("d")),
            (Some(0), Some(2), Some(3))
        );
    }

    #[test]
    fn a_used_word_is_dropped_when_it_is_not_used_again() {
        let mut cache = cache(2, &["a", "b"]);
        assert_eq!(cache.get("a"), Some(0));
        cache.insert("c".to_owned(), 2);
        cache.insert("d".to_owned(), 3);
        assert_eq!(cache.get("a"), None);
        assert_eq!((cache.get("c"), cache.get("d")), (Some(2), Some(3)));
    }

    #[test]
    fn a_word_added_again_gets_its_new_value() {
        let cache = cache(2, &["a", "b", "a"]);
        assert_eq!((cache.get("a"), cache.get("b")), (Some(2), Some(1)));
    }

    #[test]
    fn an_emptied_cache_fills_again() {
        let mut cache = cache(2, &["a", "b", "c"]);
        cache.clear();
        assert_eq!(cache.get("c"), None);
        cache.insert("d".to_owned(), 3);
        assert_eq!(cache.get("d"), Some(3));
    }

    #[test]
    fn a_cache_of_no_values_keeps_none() {
        let cache = cache(0, &["a"]);
        assert_eq!(cache.get("a"), None);
    }
}
