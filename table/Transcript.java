import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;

/** The files a game writes while it runs. */
final class Transcript {
  private static final long START = System.currentTimeMillis();

  static Path out;

  private static final Set<String> failed = ConcurrentHashMap.newKeySet();

  /** Something the table wanted to know could not be worked out, so it goes on with a guess. */
  static void checkFailed(String what, RuntimeException e) {
    if (!failed.add(what + e)) return;
    log("CHECK FAILED for " + what + ": " + e);
    e.printStackTrace();
  }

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
