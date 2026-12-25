import java.io.*;
import java.nio.file.*;

/** The files a game writes while it runs. */
final class Transcript {
  private static final long START = System.currentTimeMillis();

  static Path out;

  static synchronized void log(String s) {
    try {
      Files.writeString(
          out.resolve("transcript.log"),
          String.format("[%6.1f] %s%n", (System.currentTimeMillis() - START) / 1000.0, s),
          StandardOpenOption.CREATE,
          StandardOpenOption.APPEND);
    } catch (IOException e) {
      e.printStackTrace();
    }
  }
}
