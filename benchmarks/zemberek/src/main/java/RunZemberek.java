import java.io.BufferedReader;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;
import zemberek.morphology.TurkishMorphology;
import zemberek.morphology.analysis.AnalysisFormatters;
import zemberek.morphology.analysis.SentenceAnalysis;
import zemberek.morphology.analysis.SentenceWordAnalysis;
import zemberek.morphology.analysis.SingleAnalysis;
import zemberek.morphology.analysis.WordAnalysis;

/**
 * Analyzes sentences with Zemberek and writes, for each word, the analysis its
 * disambiguator chooses and all the others, in the JSON format of
 * benchmarks/run_zeyrek.py.
 *
 * <p>java -jar zemberek-benchmark.jar SENTENCES OUTPUT
 *
 * <p>SENTENCES has a sentence on each line, its words separated by tabs.
 */
public class RunZemberek {

  public static void main(String[] args) throws Exception {
    // Startup: loading the lexicon and the disambiguator's model.
    long start = System.nanoTime();
    TurkishMorphology morphology = TurkishMorphology.createWithDefaults();
    choose(morphology, List.of("ev"));
    double startup = (System.nanoTime() - start) / 1e9;
    // Only analyzing and choosing is timed, not writing the results.
    long nanos = 0;
    int count = 0;
    try (BufferedReader lines =
            Files.newBufferedReader(Paths.get(args[0]), StandardCharsets.UTF_8);
        PrintWriter output =
            new PrintWriter(Files.newBufferedWriter(Paths.get(args[1]), StandardCharsets.UTF_8))) {
      String line;
      while ((line = lines.readLine()) != null) {
        List<String> words =
            line.trim().isEmpty() ? List.of() : Arrays.asList(line.split("\t", -1));
        List<String> tokens = new ArrayList<>();
        if (!words.isEmpty()) {
          start = System.nanoTime();
          SentenceAnalysis sentence = choose(morphology, words);
          nanos += System.nanoTime() - start;
          for (SentenceWordAnalysis word : sentence) {
            tokens.add(token(word.getBestAnalysis(), word.getWordAnalysis().getAnalysisResults()));
          }
        }
        output.println("[" + String.join(", ", tokens) + "]");
        count += words.size();
      }
    }
    double seconds = nanos / 1e9;
    String stats =
        String.format(
            Locale.ROOT,
            "{\"system\": \"zemberek 0.17.1\", \"startup_seconds\": %.3f, \"words\": %d,"
                + " \"seconds\": %.3f, \"peak_memory_mb\": %s}",
            startup,
            count,
            seconds,
            peakMemoryMb());
    String statsPath = args[1].replaceAll("\\.jsonl$", "") + ".stats.json";
    Files.write(Paths.get(statsPath), stats.getBytes(StandardCharsets.UTF_8));
    System.err.printf(
        Locale.ROOT,
        "zemberek: started in %.1fs, %d words in %.1fs%n",
        startup,
        count,
        seconds);
  }

  static SentenceAnalysis choose(TurkishMorphology morphology, List<String> words) {
    List<WordAnalysis> analyses = new ArrayList<>();
    for (String word : words) {
      analyses.add(morphology.analyze(word));
    }
    return morphology.disambiguate(String.join(" ", words), analyses);
  }

  /** The peak resident memory of the process, on Linux. */
  static String peakMemoryMb() {
    try {
      for (String line : Files.readAllLines(Paths.get("/proc/self/status"))) {
        if (line.startsWith("VmHWM:")) {
          return String.format(Locale.ROOT, "%.1f", Long.parseLong(line.split("\\s+")[1]) / 1024.0);
        }
      }
    } catch (Exception e) {
      // Not on Linux.
    }
    return "null";
  }

  /**
   * The analysis in Oflazer's style, starting with the root of its dictionary item,
   * "kitap" in "kitabı", as zeyrek's runner writes it. Zemberek's formatter starts
   * with the stem as it is written in the word, "kitab".
   */
  static String oflazer(SingleAnalysis analysis) {
    String formatted = AnalysisFormatters.OFLAZER_STYLE.format(analysis);
    String stem = analysis.getStem();
    if (formatted.startsWith(stem + "+")) {
      return analysis.getDictionaryItem().root + formatted.substring(stem.length());
    }
    return formatted;
  }

  /** The root, then the stem after each derivational suffix. */
  static List<String> lemmas(SingleAnalysis analysis) {
    Set<String> lemmas = new LinkedHashSet<>();
    lemmas.add(analysis.getDictionaryItem().root);
    List<String> derived = analysis.getLemmas();
    lemmas.addAll(derived.subList(Math.min(1, derived.size()), derived.size()));
    return new ArrayList<>(lemmas);
  }

  static String token(SingleAnalysis chosen, List<SingleAnalysis> candidates) {
    boolean known = chosen != null && !chosen.isUnknown();
    List<String> formatted = new ArrayList<>();
    Set<String> candidateLemmas = new TreeSet<>();
    for (SingleAnalysis analysis : candidates) {
      if (analysis.isUnknown()) {
        continue;
      }
      formatted.add(oflazer(analysis));
      candidateLemmas.addAll(lemmas(analysis));
    }
    return "{\"root\": "
        + (known ? json(chosen.getDictionaryItem().root) : "null")
        + ", \"lemmas\": "
        + (known ? json(lemmas(chosen)) : "[]")
        + ", \"analysis\": "
        + (known ? json(oflazer(chosen)) : "null")
        + ", \"candidates\": "
        + json(formatted)
        + ", \"candidate_lemmas\": "
        + json(candidateLemmas)
        + "}";
  }

  static String json(Collection<String> values) {
    List<String> items = new ArrayList<>();
    for (String value : values) {
      items.add(json(value));
    }
    return "[" + String.join(", ", items) + "]";
  }

  static String json(String value) {
    StringBuilder result = new StringBuilder("\"");
    for (char c : value.toCharArray()) {
      if (c == '"' || c == '\\') {
        result.append('\\').append(c);
      } else if (c < 0x20) {
        result.append(String.format("\\u%04x", (int) c));
      } else {
        result.append(c);
      }
    }
    return result.append('"').toString();
  }
}
