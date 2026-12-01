import com.google.common.io.Resources;
import java.io.*;
import java.nio.charset.StandardCharsets;
import zemberek.lm.LmVocabulary;
import zemberek.lm.compression.SmoothLm;

/** Writes lm-unigram.slm as text: a header line, then "word<TAB>log probability" per entry. */
public class DumpUnigram {
  public static void main(String[] args) throws Exception {
    SmoothLm lm;
    try (InputStream is = Resources.getResource("lm-unigram.slm").openStream()) {
      lm = SmoothLm.builder(is).build();
    }
    LmVocabulary v = lm.getVocabulary();
    try (PrintWriter pw = new PrintWriter(new OutputStreamWriter(new FileOutputStream(args[0]), StandardCharsets.UTF_8))) {
      pw.println("#log_base\t" + lm.getLogBase() + "\tunknown\t" + v.getUnknownWord() + "\t" + lm.getUnigramProbability(v.getUnknownWordIndex()));
      for (int i = 0; i < v.size(); i++) {
        pw.println(v.getWord(i) + "\t" + lm.getUnigramProbability(i));
      }
    }
  }
}
