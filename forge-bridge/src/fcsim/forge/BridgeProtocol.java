package fcsim.forge;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Line-delimited JSON-RPC transport between the Forge JVM worker and Python fcsim.
 * Captures the original System.out for protocol frames and redirects System.out to System.err
 * so Forge's internal stdout logging can never corrupt JSON messages.
 */
public final class BridgeProtocol {
    public static final Gson GSON = new GsonBuilder().disableHtmlEscaping().create();

    private final PrintStream out;
    private final BufferedReader in;
    private final AtomicInteger nextId = new AtomicInteger(1);

    public BridgeProtocol(PrintStream protocolOut, BufferedReader protocolIn) {
        this.out = protocolOut;
        this.in = protocolIn;
    }

    public static BridgeProtocol attachStdio() {
        PrintStream realOut = System.out;
        System.setOut(System.err);
        BufferedReader realIn = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        return new BridgeProtocol(realOut, realIn);
    }

    public synchronized void send(JsonObject msg) {
        out.println(GSON.toJson(msg));
        out.flush();
    }

    public synchronized JsonObject readLine() throws IOException {
        while (true) {
            String line = in.readLine();
            if (line == null) {
                return null;
            }
            line = line.trim();
            if (line.isEmpty()) {
                continue;
            }
            return JsonParser.parseString(line).getAsJsonObject();
        }
    }

    /**
     * Send a decision request to Python and block until the matching response arrives.
     * Returns null if EOF or protocol error (caller falls back to Forge AI).
     */
    public synchronized JsonObject request(JsonObject payload) {
        int reqId = nextId.getAndIncrement();
        payload.addProperty("kind", "decision");
        payload.addProperty("id", reqId);
        send(payload);
        try {
            JsonObject resp = readLine();
            if (resp == null) {
                return null;
            }
            return resp;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] protocol read error: " + e);
            return null;
        }
    }
}
