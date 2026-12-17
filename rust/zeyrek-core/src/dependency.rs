//! The neural network of Zemberek's dependency parser, with its model file
//! `dep_boun_medium_int8.bin.gz`. Python: `zeyrek/biaffine.py`. Java:
//! `BiaffineDependencyModel` and `ChuLiuEdmonds` of Zemberek's `zemberek-dependency`.
//!
//! Each UD word is its lemma, the letters of its form, its UPOS, XPOS and features.
//! A bidirectional GRU, two layers in the bundled model, reads the words of the
//! sentence, and a biaffine scorer scores every head each word can have. Another
//! scores the relations a word can have to a head. For the four best heads of each
//! word, half the score of their best relation is added to the head's score. The best
//! tree with a single root is then chosen with the Chu-Liu/Edmonds algorithm.
//!
//! The arithmetic is Zemberek's: 32-bit floats, with fused multiply-adds where Java
//! calls `Math.fma` and in the same order, so the scores are Java's, bit for bit.

use std::collections::HashMap;

use crate::binary::Reader;
use crate::data::{Error, error};
use crate::spelling::{gunzip_bytes, lower};

const MAGIC: u32 = 0x5A44_4550; // "ZDEP"
const ROOT_ID: usize = 1;
const UNK_ID: usize = 2;
const CHAR_PAD_ID: usize = 0;
const CHAR_BOS_ID: usize = 1;
const CHAR_EOS_ID: usize = 2;
const CHAR_UNK_ID: usize = 3;
const MAX_WORD_CHARS: usize = 32;
const LEAKY_RELU_SLOPE: f32 = 0.1;
const LAYER_NORM_EPS: f32 = 1e-5;
const JOINT_HEADS: usize = 4;
const JOINT_RELATION_WEIGHT: f32 = 0.5;

/// A UD word: its form, lemma, UPOS, XPOS and features, such as
/// `("kitapları", "kitap", "NOUN", "_", "Case=Acc|Number=Plur|Person=3")`.
pub type UdWord<'a> = (&'a str, &'a str, &'a str, &'a str, &'a str);

/// The head of a word in the tree, with the scores it was chosen by. Python:
/// `zeyrek.biaffine.Attachment`.
struct Attachment {
    head: usize,
    label: usize,
    /// The score of each head the word can have.
    head_scores: Vec<f64>,
    /// The same scores, with the best relation's score added to those of the likeliest
    /// heads. The tree is chosen by these.
    joint_scores: Vec<f64>,
    /// The score of each relation to the head.
    label_scores: Vec<f32>,
    /// The head with the highest joint score but this one, and the best relation to it.
    other: Option<(usize, usize)>,
}

/// How sure the network is of a word's head and relation, and the next best ones.
/// Python: `zeyrek.biaffine.Confidence`, which describes the fields.
pub struct Confidence {
    pub head: usize,
    pub deprel: String,
    pub head_probability: f32,
    pub deprel_probability: f32,
    pub head_margin: f32,
    pub deprel_margin: f32,
    pub other_head: Option<usize>,
    pub other_head_deprel: Option<String>,
    pub other_deprel: Option<String>,
}

/// A matrix of 32-bit floats, one row after another.
struct Matrix {
    rows: usize,
    cols: usize,
    values: Vec<f32>,
}

impl Matrix {
    fn row(&self, r: usize) -> &[f32] {
        &self.values[r * self.cols..(r + 1) * self.cols]
    }

    /// `W * x + bias`. Java: `QuantizedMatrix.matVecAddBias`.
    fn affine(&self, x: &[f32], bias: &[f32]) -> Vec<f32> {
        (0..self.rows)
            .map(|r| dot4(self.row(r), x) + bias[r])
            .collect()
    }

    /// `x^T * W`. Java: `QuantizedMatrix.vecMat`.
    fn vec_mat(&self, x: &[f32]) -> Vec<f32> {
        let mut out = vec![0.0f32; self.cols];
        for (r, &xr) in x.iter().enumerate().take(self.rows) {
            if xr == 0.0 {
                continue;
            }
            for (o, &w) in out.iter_mut().zip(self.row(r)) {
                *o = xr.mul_add(w, *o);
            }
        }
        out
    }

    /// `u^T * W * v`. Java: `QuantizedMatrix.bilinear`.
    fn bilinear(&self, u: &[f32], v: &[f32]) -> f32 {
        let mut total = 0.0f32;
        for (r, &ur) in u.iter().enumerate().take(self.rows) {
            if ur != 0.0 {
                total = ur.mul_add(dot4(self.row(r), v), total);
            }
        }
        total
    }
}

/// A dot product with four running sums, as Java's `QuantizedMatrix.dot4`.
fn dot4(a: &[f32], b: &[f32]) -> f32 {
    let len = a.len();
    let (mut s0, mut s1, mut s2, mut s3) = (0.0f32, 0.0f32, 0.0f32, 0.0f32);
    let mut c = 0;
    while c + 3 < len {
        s0 = a[c].mul_add(b[c], s0);
        s1 = a[c + 1].mul_add(b[c + 1], s1);
        s2 = a[c + 2].mul_add(b[c + 2], s2);
        s3 = a[c + 3].mul_add(b[c + 3], s3);
        c += 4;
    }
    let mut sum = (s0 + s1) + (s2 + s3);
    while c < len {
        sum = a[c].mul_add(b[c], sum);
        c += 1;
    }
    sum
}

struct Linear {
    weights: Matrix,
    bias: Vec<f32>,
}

impl Linear {
    fn apply(&self, x: &[f32]) -> Vec<f32> {
        self.weights.affine(x, &self.bias)
    }
}

struct Gru {
    input: Linear,
    hidden: Linear,
}

impl Gru {
    /// The hidden states over the inputs, with PyTorch's gates: reset, update, new.
    fn run<'a>(&self, inputs: impl Iterator<Item = &'a Vec<f32>>, size: usize) -> Vec<Vec<f32>> {
        let mut h = vec![0.0f32; size];
        let mut out = Vec::new();
        for x in inputs {
            let gi = self.input.apply(x);
            let gh = self.hidden.apply(&h);
            for i in 0..size {
                let r = sigmoid(gi[i] + gh[i]);
                let z = sigmoid(gi[size + i] + gh[size + i]);
                let n = f64::from(gi[2 * size + i] + r * gh[2 * size + i]).tanh() as f32;
                h[i] = (1.0 - z) * n + z * h[i];
            }
            out.push(h.clone());
        }
        out
    }
}

fn sigmoid(x: f32) -> f32 {
    (1.0 / (1.0 + (-f64::from(x)).exp())) as f32
}

fn leaky_relu(values: &mut [f32]) {
    for v in values.iter_mut() {
        if *v < 0.0 {
            *v *= LEAKY_RELU_SLOPE;
        }
    }
}

/// A vector for each word of the sentence and for the root before them, with a 1
/// after the leaky ReLU of the layer, for the biaffine scorers' bias.
fn mlp(layer: &Linear, states: &[Vec<f32>]) -> Vec<Vec<f32>> {
    states
        .iter()
        .map(|state| {
            let mut v = layer.apply(state);
            leaky_relu(&mut v);
            v.push(1.0);
            v
        })
        .collect()
}

impl Reader<'_> {
    fn f32s(&mut self, count: usize) -> Result<Vec<f32>, Error> {
        Ok(self
            .ints(count)?
            .into_iter()
            .map(|bits| f32::from_bits(bits as u32))
            .collect())
    }

    /// An array of floats, written after its length.
    fn floats(&mut self, size: usize) -> Result<Vec<f32>, Error> {
        let count = self.count()?;
        if count != size {
            return error(format!("Expected {size} values, not {count}."));
        }
        self.f32s(count)
    }

    fn strings(&mut self) -> Result<Vec<String>, Error> {
        (0..self.count()?)
            .map(|_| {
                let length = self.count()?;
                String::from_utf8(self.bytes(length)?.to_vec())
                    .or_else(|_| error("A string of the model isn't UTF-8."))
            })
            .collect()
    }

    /// A matrix of 32-bit floats or of int8 values with the scale of each row, as
    /// 32-bit floats.
    fn matrix(&mut self, rows: usize, cols: usize) -> Result<Matrix, Error> {
        let dtype = self.bytes(1)?[0];
        let shape = (self.count()?, self.count()?);
        if shape != (rows, cols) {
            return error(format!("Expected a {rows}x{cols} matrix, not {shape:?}."));
        }
        let Some(size) = rows.checked_mul(cols) else {
            return error("A matrix is too large.");
        };
        let values = match dtype {
            0 => self.f32s(size)?,
            1 => {
                let scales = self.f32s(rows)?;
                let data = self.bytes(size)?;
                data.iter()
                    .enumerate()
                    .map(|(i, &q)| f32::from(q as i8) * scales[i / cols])
                    .collect()
            }
            _ => return error(format!("Unsupported matrix type {dtype}.")),
        };
        Ok(Matrix { rows, cols, values })
    }

    fn linear(&mut self, rows: usize, cols: usize) -> Result<Linear, Error> {
        Ok(Linear {
            weights: self.matrix(rows, cols)?,
            bias: self.floats(rows)?,
        })
    }
}

fn vocabulary(words: &[String]) -> HashMap<String, usize> {
    let mut ids = HashMap::new();
    for (i, word) in words.iter().enumerate() {
        ids.entry(word.clone()).or_insert(i);
    }
    ids
}

/// Zemberek's dependency parser model. [`DependencyModel::parse`] gives the head and
/// relation of each UD word of a sentence.
pub struct DependencyModel {
    kernel_sizes: Vec<usize>,
    hidden: usize,
    char_out: usize,
    labels: Vec<String>,
    root_label: usize,
    lemma_ids: HashMap<String, usize>,
    upos_ids: HashMap<String, usize>,
    xpos_ids: HashMap<String, usize>,
    feat_ids: HashMap<String, usize>,
    char_ids: HashMap<char, usize>,
    lemma_embedding: Matrix,
    char_embedding: Matrix,
    convolutions: Vec<Linear>,
    upos_embedding: Matrix,
    xpos_embedding: Matrix,
    feat_embedding: Matrix,
    projection: Linear,
    gamma: Vec<f32>,
    beta: Vec<f32>,
    layers: Vec<(Gru, Gru)>,
    arc_dep: Linear,
    arc_head: Linear,
    arc_biaffine: Matrix,
    rel_dep: Linear,
    rel_head: Linear,
    rel_biaffine: Vec<Matrix>,
}

impl DependencyModel {
    /// Reads a model file in Zemberek's format, gzipped or not.
    pub fn new(model: &[u8]) -> Result<DependencyModel, Error> {
        let unzipped;
        let data = if model.starts_with(&[0x1f, 0x8b]) {
            unzipped = gunzip_bytes(model)?;
            &unzipped[..]
        } else {
            model
        };
        let mut r = Reader::new(data, "dependency model");
        if r.int()? as u32 != MAGIC || r.int()? != 1 {
            return error("This is not a dependency model of Zemberek 0.21.0.");
        }
        let lemma_dim = r.count()?;
        let char_dim = r.count()?;
        let kernel_count = r.count()?;
        let kernel_sizes = (0..kernel_count)
            .map(|_| r.count())
            .collect::<Result<Vec<_>, _>>()?;
        // The character CNN pads each word to the longest kernel. A word has at most
        // MAX_WORD_CHARS letters and two markers, so a longer kernel is only padding.
        let longest = MAX_WORD_CHARS + 2;
        if kernel_sizes.is_empty() || kernel_sizes.iter().any(|k| !(1..=longest).contains(k)) {
            return error(format!(
                "The model has a kernel size outside 1 to {longest}."
            ));
        }
        let filters = r.count()?;
        let upos_dim = r.count()?;
        let xpos_dim = r.count()?;
        let feat_dim = r.count()?;
        let proj_dim = r.count()?;
        let layer_count = r.count()?;
        let hidden = r.count()?;
        let arc_dim = r.count()?;
        let rel_dim = r.count()?;

        let lemmas = r.strings()?;
        let chars = r.strings()?;
        let upos = r.strings()?;
        let xpos = r.strings()?;
        let feats = r.strings()?;
        let labels = r.strings()?;
        let Some(root_label) = labels.iter().position(|label| label == "root") else {
            return error("The model has no root label.");
        };
        // A character is its vocabulary entry's first character, and the last entry
        // wins, as in Zemberek.
        let char_ids = chars
            .iter()
            .enumerate()
            .skip(CHAR_UNK_ID + 1)
            .filter_map(|(i, c)| c.chars().next().map(|c| (c, i)))
            .collect();

        let lemma_embedding = r.matrix(lemmas.len(), lemma_dim)?;
        let char_embedding = r.matrix(chars.len(), char_dim)?;
        let convolutions = kernel_sizes
            .iter()
            .map(|&k| r.linear(filters, k * char_dim))
            .collect::<Result<Vec<_>, _>>()?;
        let upos_embedding = r.matrix(upos.len(), upos_dim)?;
        let xpos_embedding = r.matrix(xpos.len(), xpos_dim)?;
        let feat_embedding = r.matrix(feats.len(), feat_dim)?;
        let char_out = kernel_sizes.len() * filters;
        let raw_dim = lemma_dim + char_out + upos_dim + xpos_dim + feat_dim;
        let projection = r.linear(proj_dim, raw_dim)?;
        let gamma = r.floats(proj_dim)?;
        let beta = r.floats(proj_dim)?;
        let mut layers = Vec::new();
        for layer in 0..layer_count {
            let in_dim = if layer == 0 { proj_dim } else { 2 * hidden };
            let mut gru = || -> Result<Gru, Error> {
                Ok(Gru {
                    input: r.linear(3 * hidden, in_dim)?,
                    hidden: r.linear(3 * hidden, hidden)?,
                })
            };
            let forward = gru()?;
            let backward = gru()?;
            layers.push((forward, backward));
        }
        let arc_dep = r.linear(arc_dim, 2 * hidden)?;
        let arc_head = r.linear(arc_dim, 2 * hidden)?;
        let arc_biaffine = r.matrix(arc_dim + 1, arc_dim + 1)?;
        let rel_dep = r.linear(rel_dim, 2 * hidden)?;
        let rel_head = r.linear(rel_dim, 2 * hidden)?;
        let rel_biaffine = labels
            .iter()
            .map(|_| r.matrix(rel_dim + 1, rel_dim + 1))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(DependencyModel {
            kernel_sizes,
            hidden,
            char_out,
            root_label,
            lemma_ids: vocabulary(&lemmas),
            upos_ids: vocabulary(&upos),
            xpos_ids: vocabulary(&xpos),
            feat_ids: vocabulary(&feats),
            labels,
            char_ids,
            lemma_embedding,
            char_embedding,
            convolutions,
            upos_embedding,
            xpos_embedding,
            feat_embedding,
            projection,
            gamma,
            beta,
            layers,
            arc_dep,
            arc_head,
            arc_biaffine,
            rel_dep,
            rel_head,
            rel_biaffine,
        })
    }

    /// The character CNN's features of a word: the maximum of each filter over the
    /// windows of its letters.
    fn char_features(&self, form: &str, out: &mut Vec<f32>) {
        let mut ids = vec![CHAR_BOS_ID];
        ids.extend(
            form.chars()
                .take(MAX_WORD_CHARS)
                .map(|c| *self.char_ids.get(&c).unwrap_or(&CHAR_UNK_ID)),
        );
        ids.push(CHAR_EOS_ID);
        let length = ids.len();
        let longest = self.kernel_sizes.iter().copied().max().unwrap_or(1);
        ids.resize(length.max(longest), CHAR_PAD_ID);
        let sequence: Vec<f32> = ids
            .iter()
            .flat_map(|&id| self.char_embedding.row(id).iter().copied())
            .collect();
        let dim = self.char_embedding.cols;
        for (&k, convolution) in self.kernel_sizes.iter().zip(&self.convolutions) {
            let mut best = vec![f32::NEG_INFINITY; convolution.bias.len()];
            for start in 0..=(length.max(k) - k) {
                let window = &sequence[start * dim..(start + k) * dim];
                for (b, v) in best.iter_mut().zip(convolution.apply(window)) {
                    let v = if v > 0.0 { v } else { 0.0 };
                    if v > *b {
                        *b = v;
                    }
                }
            }
            out.extend(best);
        }
    }

    fn word_input(&self, (form, lemma, upos, xpos, feats): UdWord) -> Vec<f32> {
        let lemma_id = *self.lemma_ids.get(&lower(lemma)).unwrap_or(&UNK_ID);
        let mut raw = self.lemma_embedding.row(lemma_id).to_vec();
        if form.is_empty() {
            raw.resize(raw.len() + self.char_out, 0.0);
        } else {
            self.char_features(form, &mut raw);
        }
        let id = |ids: &HashMap<String, usize>, key: &str| *ids.get(key).unwrap_or(&UNK_ID);
        raw.extend(self.upos_embedding.row(id(&self.upos_ids, upos)));
        raw.extend(self.xpos_embedding.row(id(&self.xpos_ids, xpos)));
        let mut feat_vector = vec![0.0f32; self.feat_embedding.cols];
        let mut matched = 0;
        if feats != "_" {
            for feat in feats.split('|') {
                if let Some(&feat_id) = self.feat_ids.get(feat) {
                    for (v, w) in feat_vector.iter_mut().zip(self.feat_embedding.row(feat_id)) {
                        *v += w;
                    }
                    matched += 1;
                }
            }
        }
        if matched > 1 {
            let scale = 1.0f32 / matched as f32;
            for v in feat_vector.iter_mut() {
                *v *= scale;
            }
        }
        raw.extend(feat_vector);
        raw
    }

    fn root_input(&self) -> Vec<f32> {
        let mut raw = self.lemma_embedding.row(ROOT_ID).to_vec();
        raw.resize(raw.len() + self.char_out, 0.0);
        raw.extend(self.upos_embedding.row(ROOT_ID));
        raw.extend(self.xpos_embedding.row(ROOT_ID));
        raw.resize(raw.len() + self.feat_embedding.cols, 0.0);
        raw
    }

    /// The input projection, layer normalization and ReLU.
    fn project(&self, raw: &[f32]) -> Vec<f32> {
        let x = self.projection.apply(raw);
        let d = x.len() as f32;
        let mut mean = 0.0f32;
        for v in &x {
            mean += v;
        }
        mean /= d;
        let mut variance = 0.0f32;
        for v in &x {
            let diff = v - mean;
            variance += diff * diff;
        }
        variance /= d;
        let scale = (1.0 / f64::from(variance + LAYER_NORM_EPS).sqrt()) as f32;
        x.iter()
            .zip(&self.gamma)
            .zip(&self.beta)
            .map(|((&v, &g), &b)| {
                let norm = (v - mean) * scale * g + b;
                if norm > 0.0 { norm } else { 0.0 }
            })
            .collect()
    }

    /// The head and relation of each word: the head's number, from 1, or 0 for the
    /// root of the sentence.
    pub fn parse(&self, words: &[UdWord]) -> Vec<(usize, String)> {
        self.attach(words)
            .into_iter()
            .map(|a| (a.head, self.labels[a.label].clone()))
            .collect()
    }

    /// The head of each word and the scores it was chosen by.
    fn attach(&self, words: &[UdWord]) -> Vec<Attachment> {
        if words.is_empty() {
            return Vec::new();
        }
        let mut states = vec![self.project(&self.root_input())];
        states.extend(words.iter().map(|&w| self.project(&self.word_input(w))));
        for (forward, backward) in &self.layers {
            let ahead = forward.run(states.iter(), self.hidden);
            let mut behind = backward.run(states.iter().rev(), self.hidden);
            behind.reverse();
            states = ahead
                .into_iter()
                .zip(behind)
                .map(|(mut f, b)| {
                    f.extend(b);
                    f
                })
                .collect();
        }

        let arc_deps = mlp(&self.arc_dep, &states);
        let arc_heads = mlp(&self.arc_head, &states);
        let size = states.len();
        let mut scores = vec![vec![0.0f64; size]];
        for (dep, arc_dep) in arc_deps.iter().enumerate().skip(1) {
            let projected = self.arc_biaffine.vec_mat(arc_dep);
            let row = (0..size)
                .map(|head| {
                    if head == dep {
                        return -1e9;
                    }
                    let mut score = 0.0f32;
                    for (p, h) in projected.iter().zip(&arc_heads[head]) {
                        score += p * h;
                    }
                    f64::from(score)
                })
                .collect();
            scores.push(row);
        }

        let rel_deps = mlp(&self.rel_dep, &states);
        let rel_heads = mlp(&self.rel_head, &states);
        let mut joint = scores.clone();
        let mut candidates = Vec::with_capacity(size);
        for dep in 1..size {
            let projected: Vec<Vec<f32>> = self
                .rel_biaffine
                .iter()
                .map(|matrix| matrix.vec_mat(&rel_deps[dep]))
                .collect();
            let best: Vec<(usize, Vec<f32>)> = best_heads(&scores[dep], dep)
                .into_iter()
                .map(|head| {
                    let logits = projected.iter().map(|p| dot4(p, &rel_heads[head]));
                    (head, logits.collect())
                })
                .collect();
            for (head, label_scores) in &best {
                let score = label_scores[self.best_label(label_scores, *head)];
                if score.is_finite() {
                    joint[dep][*head] += f64::from(JOINT_RELATION_WEIGHT * score);
                }
            }
            candidates.push(best);
        }

        decode_single_root(&joint)
            .into_iter()
            .zip(scores)
            .zip(joint)
            .enumerate()
            .skip(1)
            .zip(candidates)
            .map(|((dep, ((head, head_scores), joint_scores)), candidates)| {
                let relations = |head: usize| -> Vec<f32> {
                    match candidates.iter().find(|(h, _)| *h == head) {
                        Some((_, label_scores)) => label_scores.clone(),
                        None => self
                            .rel_biaffine
                            .iter()
                            .map(|matrix| matrix.bilinear(&rel_deps[dep], &rel_heads[head]))
                            .collect(),
                    }
                };
                let label_scores = relations(head);
                let other = (0..size)
                    .filter(|&h| h != dep && h != head)
                    .reduce(|best, h| {
                        if joint_scores[h] > joint_scores[best] {
                            h
                        } else {
                            best
                        }
                    })
                    .map(|other| (other, self.best_label(&relations(other), other)));
                Attachment {
                    head,
                    label: self.best_label(&label_scores, head),
                    head_scores,
                    joint_scores,
                    label_scores,
                    other,
                }
            })
            .collect()
    }

    /// The relation with the highest score. Only the root of the sentence has the
    /// relation `root`.
    fn best_label(&self, label_scores: &[f32], head: usize) -> usize {
        if head == 0 {
            return self.root_label;
        }
        self.highest_label(label_scores, None).unwrap_or(0)
    }

    /// The relation other than `root` and `except` with the highest score.
    fn highest_label(&self, label_scores: &[f32], except: Option<usize>) -> Option<usize> {
        let mut best: Option<(usize, f32)> = None;
        for (label, &score) in label_scores.iter().enumerate() {
            if label != self.root_label
                && Some(label) != except
                && best.is_none_or(|(_, highest)| score > highest)
            {
                best = Some((label, score));
            }
        }
        best.map(|(label, _)| label)
    }

    /// The head and relation of each word, as `parse` gives them, with how sure the
    /// network is of them. Java: `parseWithDiagnostics`.
    pub fn confidences(&self, words: &[UdWord]) -> Vec<Confidence> {
        self.attach(words)
            .iter()
            .enumerate()
            .map(|(i, attachment)| self.confidence(i + 1, attachment))
            .collect()
    }

    fn confidence(&self, dep: usize, attachment: &Attachment) -> Confidence {
        let Attachment {
            head,
            label,
            head_scores,
            joint_scores,
            label_scores,
            other,
        } = attachment;
        let heads = head_scores.iter().enumerate().filter(|(h, _)| *h != dep);
        let mut confidence = Confidence {
            head: *head,
            deprel: self.labels[*label].clone(),
            head_probability: probability(head_scores[*head], heads.map(|(_, &score)| score)),
            deprel_probability: 1.0,
            head_margin: f32::INFINITY,
            deprel_margin: f32::INFINITY,
            other_head: None,
            other_head_deprel: None,
            other_deprel: None,
        };
        if let Some((other, other_label)) = *other {
            confidence.other_head = Some(other);
            confidence.other_head_deprel = Some(self.labels[other_label].clone());
            // Unlike Zemberek, which compares the head scores alone: the joint scores
            // choose the head, so only their margin shows how close the choice was.
            confidence.head_margin = (joint_scores[*head] - joint_scores[other]) as f32;
        }
        if *head != 0 {
            let labels = label_scores
                .iter()
                .enumerate()
                .filter(|(i, _)| *i != self.root_label)
                .map(|(_, &score)| f64::from(score));
            confidence.deprel_probability = probability(f64::from(label_scores[*label]), labels);
            if let Some(other) = self.highest_label(label_scores, Some(*label)) {
                confidence.deprel_margin = label_scores[*label] - label_scores[other];
                confidence.other_deprel = Some(self.labels[other].clone());
            }
        }
        confidence
    }
}

/// The heads with the highest scores, the highest first. Of heads with the same score,
/// the one with the smaller id comes first.
fn best_heads(scores: &[f64], dep: usize) -> Vec<usize> {
    let mut heads: Vec<usize> = (0..scores.len()).filter(|&head| head != dep).collect();
    heads.sort_by(|&a, &b| scores[b].total_cmp(&scores[a]));
    heads.truncate(JOINT_HEADS);
    heads
}

/// The softmax probability of one of the scores.
fn probability(score: f64, scores: impl Iterator<Item = f64> + Clone) -> f32 {
    let highest = scores.clone().fold(f64::NEG_INFINITY, f64::max);
    ((score - highest).exp() / scores.map(|s| (s - highest).exp()).sum::<f64>()) as f32
}

/// The heads of the best tree with a single word under the root, from the score of
/// each arc, `scores[dep][head]`. Node 0 is the root.
fn decode_single_root(scores: &[Vec<f64>]) -> Vec<usize> {
    let size = scores.len();
    if size <= 2 {
        return vec![0; size];
    }
    let heads = decode_arborescence(scores);
    if heads[1..].iter().filter(|&&h| h == 0).count() == 1 {
        return heads;
    }
    // Try each word as the root's only child, and keep the best tree.
    let mut best_total = f64::NEG_INFINITY;
    let mut best_heads = heads;
    for root in 1..size {
        let mut constrained = scores.to_vec();
        for dep in 1..size {
            if dep == root {
                constrained[dep] = vec![-1e18; size];
                constrained[dep][0] = scores[dep][0];
            } else {
                constrained[dep][0] = -1e18;
            }
        }
        let candidate = decode_arborescence(&constrained);
        let total: f64 = (1..size).map(|dep| constrained[dep][candidate[dep]]).sum();
        if root == 1 || total > best_total {
            best_total = total;
            best_heads = candidate;
        }
    }
    best_heads
}

/// The heads of the maximum spanning arborescence rooted at node 0, with the
/// Chu-Liu/Edmonds algorithm. `heads[0]` is 0 and means nothing.
fn decode_arborescence(scores: &[Vec<f64>]) -> Vec<usize> {
    let n = scores.len();
    let mut best_head = vec![0usize; n];
    for dep in 1..n {
        let mut best = f64::NEG_INFINITY;
        for (head, &score) in scores[dep].iter().enumerate() {
            if head != dep && score > best {
                best = score;
                best_head[dep] = head;
            }
        }
    }
    let Some(in_cycle) = find_cycle(&best_head) else {
        return best_head;
    };

    // Contract the cycle into one node, numbered after the others.
    let mut component = vec![0usize; n];
    let mut original = vec![0usize];
    for v in 1..n {
        if !in_cycle[v] {
            component[v] = original.len();
            original.push(v);
        }
    }
    let cycle_id = original.len();
    for v in 1..n {
        if in_cycle[v] {
            component[v] = cycle_id;
        }
    }
    let m = cycle_id + 1;
    let mut c_scores = vec![vec![f64::NEG_INFINITY; m]; m];
    let mut best_from: Vec<Vec<Option<(usize, usize)>>> = vec![vec![None; m]; m];
    for dep in 1..n {
        let cd = component[dep];
        for head in 0..n {
            let ch = component[head];
            if head == dep || ch == cd {
                continue;
            }
            let mut w = scores[dep][head];
            let inside = scores[dep][best_head[dep]];
            if in_cycle[dep] && w.is_finite() && inside.is_finite() {
                // The arc replaces the dependent's arc inside the cycle.
                w -= inside;
            }
            if w > c_scores[cd][ch] || best_from[cd][ch].is_none() {
                c_scores[cd][ch] = w;
                best_from[cd][ch] = Some((head, dep));
            }
        }
    }

    let c_heads = decode_arborescence(&c_scores);
    let mut result = vec![0usize; n];
    for c_node in 1..cycle_id {
        result[original[c_node]] = best_from[c_node][c_heads[c_node]].map_or(0, |(h, _)| h);
    }
    let (entering_head, entered) = best_from[cycle_id][c_heads[cycle_id]].unwrap_or((0, 0));
    for v in 1..n {
        if in_cycle[v] {
            result[v] = if v == entered {
                entering_head
            } else {
                best_head[v]
            };
        }
    }
    result
}

/// Which nodes are in the first cycle of the heads, as Zemberek finds it.
fn find_cycle(heads: &[usize]) -> Option<Vec<bool>> {
    let n = heads.len();
    // 0: not visited, -1: no cycle through it, otherwise the walk that visited it.
    let mut visited = vec![0isize; n];
    visited[0] = -1;
    for start in 1..n {
        if visited[start] != 0 {
            continue;
        }
        let mut node = start;
        while node != 0 && visited[node] == 0 {
            visited[node] = start as isize;
            node = heads[node];
        }
        if node != 0 && visited[node] == start as isize {
            let mut in_cycle = vec![false; n];
            let first = node;
            loop {
                in_cycle[node] = true;
                node = heads[node];
                if node == first {
                    return Some(in_cycle);
                }
            }
        }
        let mut walk = start;
        while walk != 0 && visited[walk] == start as isize {
            visited[walk] = -1;
            walk = heads[walk];
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_root_keeps_the_best_child_of_the_root() {
        // Words 1 and 2 both prefer the root; the best tree with one root child
        // makes 2 the child of 1.
        let scores = vec![
            vec![0.0, 0.0, 0.0],
            vec![5.0, -1e9, 1.0],
            vec![4.0, 3.0, -1e9],
        ];
        assert_eq!(decode_single_root(&scores), vec![0, 0, 1]);
    }

    #[test]
    fn a_cycle_is_broken_where_it_costs_least() {
        let scores = vec![
            vec![0.0, 0.0, 0.0, 0.0],
            vec![1.0, -1e9, 10.0, 0.0],
            vec![0.0, 10.0, -1e9, 0.0],
            vec![0.0, 0.0, 9.0, -1e9],
        ];
        assert_eq!(decode_single_root(&scores), vec![0, 0, 1, 2]);
    }

    #[cfg(feature = "bundled")]
    #[test]
    fn parses_a_sentence() {
        let model = DependencyModel::new(crate::bundled::DEPENDENCY_MODEL).unwrap();
        let words = [
            (
                "Kitapları",
                "kitap",
                "NOUN",
                "_",
                "Case=Acc|Number=Plur|Person=3",
            ),
            (
                "masaya",
                "masa",
                "NOUN",
                "_",
                "Case=Dat|Number=Sing|Person=3",
            ),
            (
                "koydum",
                "koy",
                "VERB",
                "_",
                "Aspect=Perf|Evident=Fh|Number=Sing|Person=1|Polarity=Pos|Tense=Past",
            ),
            (".", ".", "PUNCT", "Punc", "_"),
        ];
        let parsed = model.parse(&words);
        let heads: Vec<(usize, &str)> = parsed
            .iter()
            .map(|(head, label)| (*head, label.as_str()))
            .collect();
        assert_eq!(heads, [(3, "obj"), (3, "obl"), (0, "root"), (3, "punct")]);
    }
}
