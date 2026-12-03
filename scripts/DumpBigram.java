import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.stream.IntStream;
import java.util.zip.GZIPInputStream;
import zemberek.core.math.LogMath;
import zemberek.lm.LmVocabulary;
import zemberek.lm.compression.SmoothLm;
import zemberek.normalization.v2.SpanLatticePerceptronNormalizer;

/**
 * Writes normalization/lm.2gram.slm.gz as text: a header line with the log base and the
 * sentence start, sentence end and unknown words, a "word<TAB>log probability
 * <TAB>back-off" line per vocabulary entry, a "#bigrams" line, then "left<TAB>right<TAB>log
 * probability" for every bigram the model has.
 *
 * The model keeps hashes of its bigrams, not the bigrams, so every pair of words is looked up.
 * A pair the model doesn't have can match another's fingerprint; it is written too, as Zemberek
 * gives it that probability.
 */
public class DumpBigram {
  public static void main(String[] args) throws Exception {
    SmoothLm lm;
    try (InputStream is = new GZIPInputStream(
        SpanLatticePerceptronNormalizer.class.getResourceAsStream(
            "/normalization/lm.2gram.slm.gz"))) {
      lm = SmoothLm.builder(is).build();
    }
    LmVocabulary v = lm.getVocabulary();
    int size = v.size();
    String[] rows = new String[size];
    IntStream.range(0, size).parallel().forEach(left -> {
      StringBuilder sb = new StringBuilder();
      for (int right = 0; right < size; right++) {
        float probability = lm.getBigramProbabilityValue(left, right);
        if (probability != LogMath.LOG_ZERO_FLOAT) {
          sb.append(v.getWord(left)).append('\t').append(v.getWord(right)).append('\t')
              .append(probability).append('\n');
        }
      }
      rows[left] = sb.toString();
    });
    try (PrintWriter pw = new PrintWriter(new OutputStreamWriter(
        new FileOutputStream(args[0]), StandardCharsets.UTF_8))) {
      pw.println("#log_base\t" + lm.getLogBase() + "\tstart\t" + v.getSentenceStart()
          + "\tend\t" + v.getSentenceEnd() + "\tunknown\t" + v.getUnknownWord());
      for (int i = 0; i < size; i++) {
        pw.println(v.getWord(i) + "\t" + lm.getUnigramProbability(i) + "\t"
            + (float) lm.getBackoffValue(i));
      }
      pw.println("#bigrams");
      for (String row : rows) {
        pw.print(row);
      }
    }
  }
}
