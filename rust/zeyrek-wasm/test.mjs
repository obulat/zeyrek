// Runs the built module in Node. Build it first, as the README says.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { initSync, MorphAnalyzer, resourceFiles } from "./pkg/zeyrek_wasm.js";

const resources = new URL("../../src/zeyrek/resources/", import.meta.url);
initSync({ module: readFileSync(new URL("pkg/zeyrek_wasm_bg.wasm", import.meta.url)) });
const files = Object.fromEntries(
  Object.entries(resourceFiles()).map(([name, path]) => [
    name,
    new Uint8Array(readFileSync(new URL(path, resources))),
  ]),
);
const analyzer = new MorphAnalyzer(files);

test("lemmatizes a sentence", () => {
  assert.deepEqual(analyzer.lemmatize("Kitaplarımızı okuyamadıklarından üzüldüler."), [
    "kitap",
    "okumak",
    "üzülmek",
    ".",
  ]);
});

test("analyzes a word", () => {
  const lemmas = analyzer.analyzeWord("yazıldı").map((parse) => parse.lemma);
  assert.ok(lemmas.includes("yazmak"));
});

test("offsets of sentences and words are string indices", () => {
  const text = "😀 Kitapları okudum. Çocuklar 🍎 yediler.";
  const sentences = analyzer.analyzeSentences(text);
  assert.equal(sentences.length, 2);
  for (const sentence of sentences) {
    assert.equal(text.slice(sentence.start, sentence.end), sentence.text);
    for (const word of sentence.words) {
      assert.equal(text.slice(word.start, word.end), word.word);
    }
  }
});

test("analyzes informal words with the informal option", () => {
  const lemmas = (analyzer) => analyzer.analyzeWord("geliyom").map((parse) => parse.lemma);
  assert.deepEqual(lemmas(new MorphAnalyzer(files, { informal: true })), ["gelmek"]);
  assert.deepEqual(lemmas(analyzer), ["Unk"]);
});

test("names a missing file", () => {
  const { graph, ...rest } = files;
  assert.throws(() => new MorphAnalyzer(rest), {
    message: "files.graph isn't a Uint8Array of tr/morphotactics.txt",
  });
});

test("rejects an unknown option", () => {
  assert.throws(() => new MorphAnalyzer(files, { informl: true }), {
    message: "Unknown option informl, expected one of informal, ignoreDiacritics, cacheSize",
  });
});
