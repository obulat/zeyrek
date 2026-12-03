//! Readers of the binary files that Zemberek writes with Java's `DataOutputStream`, and
//! of its `MultiLevelMphf`, the minimal perfect hash that its quantized tables use. Also
//! the hashes its models are keyed with. Python: `zeyrek/binary.py`.

use crate::data::{Error, error};

/// SplitMix64's finalizer.
pub(crate) fn mix64(mut z: u64) -> u64 {
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

/// FNV-1a, 64 bits, over UTF-16 code units, as Zemberek hashes the `char`s of a string.
pub(crate) fn fnv1a64(units: impl IntoIterator<Item = u16>) -> u64 {
    units.into_iter().fold(0xCBF2_9CE4_8422_2325, |h, unit| {
        (h ^ u64::from(unit)).wrapping_mul(0x0100_0000_01B3)
    })
}

/// Reads the values Java's `DataOutputStream` writes, big-endian.
pub(crate) struct Reader<'a> {
    data: &'a [u8],
    offset: usize,
    /// The name of the file, for errors.
    name: &'static str,
}

impl<'a> Reader<'a> {
    pub(crate) fn new(data: &'a [u8], name: &'static str) -> Reader<'a> {
        Reader {
            data,
            offset: 0,
            name,
        }
    }

    pub(crate) fn bytes(&mut self, size: usize) -> Result<&'a [u8], Error> {
        let end = self.offset.checked_add(size);
        let Some(bytes) = end.and_then(|end| self.data.get(self.offset..end)) else {
            return error(format!("The {} ends too early", self.name));
        };
        self.offset += size;
        Ok(bytes)
    }

    /// `count` `int`s.
    pub(crate) fn ints(&mut self, count: usize) -> Result<Vec<i32>, Error> {
        let Some(size) = count.checked_mul(4) else {
            return error(format!("A count of the {} is too large", self.name));
        };
        Ok(self
            .bytes(size)?
            .chunks_exact(4)
            .map(|chunk| i32::from_be_bytes(chunk.try_into().expect("4 bytes")))
            .collect())
    }

    pub(crate) fn int(&mut self) -> Result<i32, Error> {
        let bytes = self.bytes(4)?;
        Ok(i32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
    }

    /// An `int` that can't be negative.
    pub(crate) fn count(&mut self) -> Result<usize, Error> {
        let value = self.int()?;
        usize::try_from(value).or_else(|_| error(format!("A negative count in the {}", self.name)))
    }

    pub(crate) fn short(&mut self) -> Result<u16, Error> {
        let bytes = self.bytes(2)?;
        Ok(u16::from_be_bytes([bytes[0], bytes[1]]))
    }

    pub(crate) fn byte(&mut self) -> Result<u8, Error> {
        Ok(self.bytes(1)?[0])
    }

    pub(crate) fn float(&mut self) -> Result<f32, Error> {
        Ok(f32::from_bits(self.int()? as u32))
    }

    pub(crate) fn double(&mut self) -> Result<f64, Error> {
        let bytes = self.bytes(8)?;
        Ok(f64::from_be_bytes(bytes.try_into().expect("8 bytes")))
    }

    /// The UTF-16 code units of a string of `writeUTF`, which writes Java's modified
    /// UTF-8: each code unit on its own, so a character outside the BMP is a pair of
    /// surrogates of 3 bytes each.
    pub(crate) fn utf16(&mut self) -> Result<Vec<u16>, Error> {
        let size = self.short()? as usize;
        let bytes = self.bytes(size)?;
        let mut units = Vec::with_capacity(size);
        let mut i = 0;
        while i < bytes.len() {
            let b = u16::from(bytes[i]);
            let continuation = |k: usize| match bytes.get(i + k) {
                Some(&c) if c & 0xC0 == 0x80 => Some(u16::from(c & 0x3F)),
                _ => None,
            };
            let (unit, width) = match (bytes[i], continuation(1), continuation(2)) {
                (0x00..=0x7F, _, _) => (b, 1),
                (0xC0..=0xDF, Some(c1), _) => (((b & 0x1F) << 6) | c1, 2),
                (0xE0..=0xEF, Some(c1), Some(c2)) => (((b & 0x0F) << 12) | (c1 << 6) | c2, 3),
                _ => return error(format!("A string of the {} is malformed", self.name)),
            };
            units.push(unit);
            i += width;
        }
        Ok(units)
    }

    /// A string of `writeUTF`.
    pub(crate) fn utf(&mut self) -> Result<String, Error> {
        String::from_utf16(&self.utf16()?)
            .or_else(|_| error(format!("A string of the {} splits a character", self.name)))
    }

    /// An unsigned variable-length integer, seven bits a byte, low bits first.
    pub(crate) fn varint(&mut self) -> Result<usize, Error> {
        let (mut value, mut shift) = (0usize, 0);
        loop {
            let b = self.byte()?;
            value |= usize::from(b & 0x7F) << shift;
            if b & 0x80 == 0 {
                return Ok(value);
            }
            shift += 7;
            if shift > 28 {
                return error(format!("A number of the {} is too long", self.name));
            }
        }
    }

    pub(crate) fn expect(&mut self, magic: i32, version: i32, what: &str) -> Result<(), Error> {
        if self.int()? != magic || self.int()? != version {
            return error(format!("Not a {what} of the {}", self.name));
        }
        Ok(())
    }
}

struct Level {
    key_count: u32,
    seeds: Vec<u8>,
    failed: Vec<i32>,
}

/// Zemberek's `MultiLevelMphf`: the slot of each of its keys, a sequence of 32-bit
/// numbers. A key it wasn't built with gets some slot, so tables check a fingerprint.
pub(crate) struct Mphf {
    levels: Vec<Level>,
}

/// The hash with no seed that a key starts from.
pub(crate) const MPHF_SEED: u32 = 0x811C_9DC5;
pub(crate) const MPHF_MULTIPLIER: u32 = 16_777_619;

/// The hash of a key, with the seed of a level, or with no seed for 0.
fn mphf_hash(key: impl IntoIterator<Item = u32>, seed: u32) -> u32 {
    let start = if seed > 0 { seed } else { MPHF_SEED };
    key.into_iter()
        .fold(start, |d, k| (d ^ k).wrapping_mul(MPHF_MULTIPLIER))
        & 0x7FFF_FFFF
}

impl Mphf {
    pub(crate) fn empty() -> Mphf {
        Mphf { levels: Vec::new() }
    }

    pub(crate) fn read(reader: &mut Reader) -> Result<Mphf, Error> {
        let mut levels = Vec::new();
        for _ in 0..reader.count()? {
            let key_count = reader.int()? as u32;
            let bucket_count = reader.count()?;
            let seeds = reader.bytes(bucket_count)?.to_vec();
            let failed_count = reader.count()?;
            let failed = reader.ints(failed_count)?;
            if key_count == 0 || seeds.is_empty() {
                return error(format!("A hash level of the {} is empty", reader.name));
            }
            levels.push(Level {
                key_count,
                seeds,
                failed,
            });
        }
        Ok(Mphf { levels })
    }

    pub(crate) fn is_empty(&self) -> bool {
        self.levels.is_empty()
    }

    /// The slot of a key, from its hash with no seed and its hash with a level's
    /// seed, or `None` if no level has it.
    pub(crate) fn find(&self, initial: u32, hash: impl Fn(u32) -> u32) -> Option<usize> {
        for (i, level) in self.levels.iter().enumerate() {
            let seed = level.seeds[initial as usize % level.seeds.len()];
            if seed != 0 {
                let slot = (hash(u32::from(seed)) % level.key_count) as usize;
                return if i == 0 {
                    Some(slot)
                } else {
                    usize::try_from(*self.levels[i - 1].failed.get(slot)?).ok()
                };
            }
        }
        None
    }

    /// The slot of a 64-bit key, split into its low and high halves.
    pub(crate) fn slot(&self, key: u64) -> usize {
        let key = [key as u32, (key >> 32) as u32];
        self.find(mphf_hash(key, 0), |seed| mphf_hash(key, seed))
            .unwrap_or(0)
    }
}

/// Zemberek's `QuantizedWeightTable`: the weights of hashed features, checked with a
/// 16-bit fingerprint of the feature. A feature that isn't in the table weighs 0.
pub(crate) struct WeightTable {
    mphf: Mphf,
    fingerprints: Vec<u16>,
    codes: Vec<u8>,
    codebook: Vec<f32>,
}

impl WeightTable {
    pub(crate) fn read(reader: &mut Reader) -> Result<WeightTable, Error> {
        reader.expect(0x5A4C_5754, 1, "weight table")?;
        let count = reader.count()?;
        let mut table = WeightTable {
            mphf: Mphf::empty(),
            fingerprints: Vec::new(),
            codes: Vec::new(),
            codebook: Vec::new(),
        };
        if count == 0 {
            return Ok(table);
        }
        table.mphf = Mphf::read(reader)?;
        table.fingerprints = (0..count)
            .map(|_| reader.short())
            .collect::<Result<_, _>>()?;
        table.codes = reader.bytes(count)?.to_vec();
        table.codebook = (0..256).map(|_| reader.float()).collect::<Result<_, _>>()?;
        Ok(table)
    }

    pub(crate) fn size(&self) -> usize {
        self.codes.len()
    }

    pub(crate) fn get(&self, key: u64) -> f32 {
        if self.mphf.is_empty() {
            return 0.0;
        }
        let slot = self.mphf.slot(key);
        let fingerprint = ((key >> 48) ^ (key >> 32) ^ (key >> 16)) as u16;
        let fingerprint = if fingerprint == 0 { 1 } else { fingerprint };
        if self.fingerprints[slot] != fingerprint {
            return 0.0;
        }
        self.codebook[self.codes[slot] as usize]
    }

    pub(crate) fn sum(&self, keys: &[u64]) -> f32 {
        keys.iter()
            .map(|&key| self.get(key))
            .fold(0.0, |a, b| a + b)
    }
}
