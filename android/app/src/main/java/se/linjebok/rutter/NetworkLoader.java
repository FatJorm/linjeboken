package se.linjebok.rutter;

import android.content.res.AssetManager;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Map;
import java.util.Set;

final class NetworkLoader {
    static RailNetwork load(AssetManager assets) throws IOException, JSONException {
        String text;
        try (InputStream input = assets.open("network.json");
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
            text = new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
        return parse(text);
    }

    static RailNetwork parse(String text) throws JSONException {
        JSONObject data = new JSONObject(text);
        if (data.getInt("version") != 1) throw new JSONException("Okänd dataversion.");
        RailNetwork network = new RailNetwork();
        network.fetchedAt = data.getString("fetched_at");
        network.skippedSections = data.getInt("skipped_sections");
        JSONObject names = data.getJSONObject("names");
        for (Iterator<String> it = names.keys(); it.hasNext();) {
            String id = it.next();
            network.names.put(id, names.getString(id));
        }
        readSets(data.getJSONObject("aliases"), network.aliases);
        readSets(data.getJSONObject("abbreviations"), network.abbreviations);
        readSets(data.getJSONObject("types"), network.types);
        readSets(data.getJSONObject("parents"), network.parents);
        JSONObject edges = data.getJSONObject("edges");
        for (Iterator<String> it = edges.keys(); it.hasNext();) {
            String from = it.next();
            if (!network.names.containsKey(from)) throw new JSONException("Okänd trafikplats i sträcka.");
            JSONObject destinations = edges.getJSONObject(from);
            Map<String, Integer> neighbours = new java.util.HashMap<>();
            for (Iterator<String> targets = destinations.keys(); targets.hasNext();) {
                String to = targets.next();
                int metres = destinations.getInt(to);
                if (!network.names.containsKey(to) || metres <= 0) throw new JSONException("Ogiltig sträcka.");
                neighbours.put(to, metres);
            }
            network.edges.put(from, neighbours);
        }
        if (network.names.isEmpty() || network.edges.isEmpty() || network.fetchedAt.isEmpty()) {
            throw new JSONException("Dataunderlaget är ofullständigt.");
        }
        for (Set<String> ids : network.aliases.values()) {
            if (!network.names.keySet().containsAll(ids)) throw new JSONException("Okänt alias.");
        }
        if (!network.names.keySet().containsAll(network.abbreviations.keySet())
                || !network.names.keySet().containsAll(network.types.keySet())
                || !network.names.keySet().containsAll(network.parents.keySet())) {
            throw new JSONException("Okänd trafikplats i linjeboksuppgifter.");
        }
        for (Set<String> codes : network.abbreviations.values()) {
            if (codes.isEmpty()) throw new JSONException("Tom trafikplatsförkortning.");
            for (String code : codes) {
                if (code.trim().isEmpty()) throw new JSONException("Tom trafikplatsförkortning.");
            }
        }
        return network;
    }

    private static void readSets(JSONObject object, Map<String, Set<String>> result) throws JSONException {
        for (Iterator<String> it = object.keys(); it.hasNext();) {
            String key = it.next();
            JSONArray array = object.getJSONArray(key);
            Set<String> values = new HashSet<>();
            for (int i = 0; i < array.length(); i++) values.add(array.getString(i));
            result.put(key, values);
        }
    }
}
