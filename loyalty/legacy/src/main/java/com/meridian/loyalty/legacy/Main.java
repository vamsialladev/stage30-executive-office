package com.meridian.loyalty.legacy;

import java.io.PrintStream;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.List;

/**
 * The old loyalty service of a fictional company, as a command. All data is synthetic.
 *
 * <pre>
 * java -jar legacy.jar batch  &lt;file&gt; &lt;directory&gt; &lt;state&gt; &lt;out&gt;
 * java -jar legacy.jar expire &lt;date&gt;             &lt;state&gt; &lt;out&gt;
 * </pre>
 */
public final class Main {
    private static final int BATCH_ARGUMENTS = 5;
    private static final int EXPIRE_ARGUMENTS = 4;

    private Main() {
    }

    public static void main(String[] args) {
        System.exit(run(args, System.err));
    }

    /** Runs one command and returns the exit code. Prints the refusal code, if any. */
    static int run(String[] args, PrintStream err) {
        try {
            execute(args);
            return 0;
        } catch (RefusedException e) {
            err.print(e.refusal().name() + "\n");
            err.flush();
            return e.refusal().exitCode();
        }
    }

    private static void execute(String[] args) throws RefusedException {
        if (args.length == BATCH_ARGUMENTS && args[0].equals("batch")) {
            batch(path(args[1]), path(args[2]), path(args[3]), outFolder(args[4]));
        } else if (args.length == EXPIRE_ARGUMENTS && args[0].equals("expire")) {
            if (Dates.date(args[1]) == null) {
                throw new RefusedException(Refusal.USAGE);
            }
            expire(args[1], path(args[2]), outFolder(args[3]));
        } else {
            throw new RefusedException(Refusal.USAGE);
        }
    }

    private static void batch(Path file, Path directoryFolder, Path stateFile, Path outFolder)
            throws RefusedException {
        List<String> lines = BatchFile.read(file);
        Ledger ledger = StateFile.read(stateFile);
        MemberDirectory directory =
                new MemberDirectory(new MockDirectoryTransport(directoryFolder));
        BatchRun run = new BatchRun(ledger, directory);
        run.run(lines);
        SafeWriter.write(outFolder, OutputFiles.ofBatch(run, ledger),
                stateFile, StateFile.write(ledger));
    }

    private static void expire(String runDate, Path stateFile, Path outFolder)
            throws RefusedException {
        Ledger ledger = StateFile.read(stateFile);
        ExpiryRun.run(ledger, runDate);
        SafeWriter.write(outFolder, OutputFiles.ofExpiry(Dates.monthOf(runDate), ledger),
                stateFile, StateFile.write(ledger));
    }

    private static Path path(String argument) throws RefusedException {
        if (argument.isEmpty()) {
            throw new RefusedException(Refusal.USAGE);
        }
        try {
            return Paths.get(argument);
        } catch (InvalidPathException e) {
            throw new RefusedException(Refusal.USAGE, e);
        }
    }

    private static Path outFolder(String argument) throws RefusedException {
        Path folder = path(argument);
        if (Files.exists(folder) && !Files.isDirectory(folder)) {
            throw new RefusedException(Refusal.USAGE);
        }
        return folder;
    }
}
