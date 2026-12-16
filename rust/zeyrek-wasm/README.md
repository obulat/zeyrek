# zeyrek-wasm

zeyrek's morphological analyzer of Turkish for JavaScript, through WebAssembly. It
runs in browsers, browser extensions and Node. It wraps `zeyrek-core`, the analyzer
in Rust that the `zeyrek-rs` Python package uses too.

## Building

```sh
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --locked --version <the version of wasm-bindgen in ../Cargo.lock>
./build.sh
node --test test.mjs
```

`build.sh` writes the module and its bindings, with TypeScript types, to `pkg/`.

## Using it

The analyzer reads zeyrek's data files from `src/zeyrek/resources`, about 10 MB.
`resourceFiles()` names them and gives their paths there. Load each one into a
`Uint8Array` and pass them all to `new MorphAnalyzer`:

```js
import init, { MorphAnalyzer, resourceFiles } from "./pkg/zeyrek_wasm.js";

await init();
// Where src/zeyrek/resources is served.
const resourcesUrl = new URL("./resources/", location.href);
const files = {};
for (const [name, path] of Object.entries(resourceFiles())) {
  const response = await fetch(new URL(path, resourcesUrl));
  files[name] = new Uint8Array(await response.arrayBuffer());
}
const analyzer = new MorphAnalyzer(files, { informal: false });

analyzer.lemmatize("Kitaplarımızı okuyamadıklarından üzüldüler.");
// ["kitap", "okumak", "üzülmek", "."]
analyzer.analyzeWord("yazıldı");
// [{ lemma: "yazmak", pos: "Verb", morphemes: [...], formatted: "..." }, ...]
const text = "Kitapları okudum. Çocuklar elma yediler.";
analyzer.analyzeSentences(text);
// [{ text, start, end, words: [{ word, start, end, best, analyses }, ...] }, ...]
```

The options are `informal`, to analyze spoken Turkish such as "geliyom" too,
`ignoreDiacritics`, to analyze "siraci" as "sıracı" and "şıracı", `innerRoots`, to
analyze "yürüttü" from "yürümek" rather than "yürütmek", and `cacheSize`, how many
words' analyses to keep. Every option is optional.

`start` and `end` are indices in the analyzed string, so
`text.slice(word.start, word.end)` is the word.

In Node, pass the module's bytes to `initSync({ module })`, as `test.mjs` does.
