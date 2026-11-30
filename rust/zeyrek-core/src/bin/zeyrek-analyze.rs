//! Analyzes each word on stdin, for comparing with zeyrek.
//!
//! Usage: `zeyrek-analyze [--informal] [--ignore-diacritics] [--paths] < words`
//!
//! Each line of output is the word, a tab, and its analyses joined with ` | `. An
//! analysis is its item id, then each morpheme as `letters:Morpheme`. With `--paths`,
//! it prints every path before duplicates are dropped instead: the stem's item id,
//! then each state as `letters/state`. With `--informal`, it uses the graph with the
//! suffixes of spoken Turkish, and with `--ignore-diacritics` it analyzes words as if
//! they had the diacritics they're missing. A word that zeyrek can't analyze either
//! prints `ERROR`
//! and the message. With `ZEYREK_BENCH=1`, it prints the load and analysis times to
//! stderr.

use std::fmt::Write as _;
use std::io::{BufRead, Write};
use std::time::Instant;

use zeyrek_core::Analysis;

const FLAGS: [&str; 3] = ["--informal", "--ignore-diacritics", "--paths"];

fn analysis_line(analysis: &Analysis) -> String {
    let mut line = analysis.item_id().to_owned();
    for (morpheme, surface) in analysis.morphemes() {
        let _ = write!(line, " {surface}:{morpheme}");
    }
    line
}

fn path_line(analysis: &Analysis) -> String {
    let mut line = analysis.stem_item_id().to_owned();
    for (state, surface) in analysis.states() {
        let _ = write!(line, " {surface}/{state}");
    }
    line
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(unknown) = args.iter().find(|a| !FLAGS.contains(&a.as_str())) {
        return Err(format!("unknown option {unknown:?}, expected any of {FLAGS:?}").into());
    }
    let flag = |name: &str| args.iter().any(|a| a == name);
    let paths = flag("--paths");

    let start = Instant::now();
    let mut analyzer = zeyrek_core::Analyzer::bundled(flag("--informal"))?;
    if flag("--ignore-diacritics") {
        analyzer = analyzer.ignoring_diacritics();
    }
    let loaded = start.elapsed();

    let words: Vec<String> = std::io::stdin().lock().lines().collect::<Result<_, _>>()?;
    let start = Instant::now();
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for word in &words {
        let result = if paths {
            analyzer
                .paths(word)
                .map(|a| a.iter().map(path_line).collect::<Vec<_>>())
        } else {
            analyzer
                .analyze(word)
                .map(|a| a.iter().map(analysis_line).collect::<Vec<_>>())
        };
        match result {
            Ok(lines) => writeln!(out, "{word}\t{}", lines.join(" | "))?,
            Err(e) => writeln!(out, "{word}\tERROR {e}")?,
        }
    }
    out.flush()?;
    if std::env::var_os("ZEYREK_BENCH").is_some() {
        let analyzed = start.elapsed();
        eprintln!(
            "load {:.1} ms, {} words in {:.1} ms ({:.2} µs/word)",
            loaded.as_secs_f64() * 1e3,
            words.len(),
            analyzed.as_secs_f64() * 1e3,
            analyzed.as_secs_f64() * 1e6 / words.len().max(1) as f64,
        );
    }
    Ok(())
}
