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
    TurkishMorphology morphology = TurkishMorphology.createWithDefaults();
    long start = System.nanoTime();
    int count = 0;
    try (BufferedReader lines =
            Files.newBufferedReader(Paths.get(args[0]), StandardCharsets.UTF_8);
        PrintWriter output =
            new PrintWriter(Files.newBufferedWriter(Paths.get(args[1]), StandardCharsets.UTF_8))) {
      String line;
      while ((line = lines.readLine()) != null) {
        List<String> words =
            line.trim().isEmpty() ? List.of() : Arrays.asList(line.split("\t", -1));
        List<WordAnalysis> analyses = new ArrayList<>();
        for (String word : words) {
          analyses.add(morphology.analyze(word));
        }
        List<String> tokens = new ArrayList<>();
        if (!words.isEmpty()) {
          SentenceAnalysis sentence =
              morphology.disambiguate(String.join(" ", words), analyses);
          for (SentenceWordAnalysis word : sentence) {
            tokens.add(token(word.getBestAnalysis(), word.getWordAnalysis().getAnalysisResults()));
          }
        }
        output.println("[" + String.join(", ", tokens) + "]");
        count += words.size();
      }
    }
    System.err.printf(
        "zemberek: %d words in %.1fs%n", count, (System.nanoTime() - start) / 1e9);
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
