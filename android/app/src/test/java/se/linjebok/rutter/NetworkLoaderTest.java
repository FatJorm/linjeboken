package se.linjebok.rutter;

import org.json.JSONException;
import org.json.JSONObject;
import org.junit.Test;

import java.util.Collections;

import static org.junit.Assert.*;

public class NetworkLoaderTest {
    private JSONObject valid() throws JSONException {
        return new JSONObject("{\"version\":1,\"fetched_at\":\"2026-01-01\","
                + "\"skipped_sections\":2,\"names\":{\"a\":\"Alpha\",\"b\":\"Beta\"},"
                + "\"abbreviations\":{\"a\":[\"Åp\"]},"
                + "\"aliases\":{\"alpha\":[\"a\"]},\"types\":{\"a\":[\"dpd\"]},"
                + "\"parents\":{\"a\":[\"Central\"]},\"edges\":{\"a\":{\"b\":1000}}}");
    }

    @Test public void parsesNetworkAndPlaceMetadata() throws Exception {
        RailNetwork network = NetworkLoader.parse(valid().toString());
        assertEquals("a", network.resolve("Alpha"));
        assertEquals("Alpha (Åp) (dpd)", network.label("a"));
        assertEquals("Central", network.parent("a"));
        assertEquals("Beta (typ ej fastställd i linjeboken)", network.label("b"));
        assertEquals(2, network.skippedSections);
        assertEquals(1000, network.distance(java.util.Arrays.asList("a", "b")));
        assertEquals(Collections.emptyList(), network.findRoutes("b", "a", 1));
    }

    private void rejects(JSONObject data) throws Exception {
        try {
            NetworkLoader.parse(data.toString());
            fail("Invalid snapshot accepted");
        } catch (JSONException expected) {
            assertNotNull(expected.getMessage());
        }
    }

    @Test public void rejectsInvalidNetworkMetadataAndReferences() throws Exception {
        JSONObject data = valid();
        data.put("version", 2);
        rejects(data);
        data = valid();
        data.put("fetched_at", "");
        rejects(data);
        data = valid();
        data.getJSONObject("edges").getJSONObject("a").put("b", 0);
        rejects(data);
        data = valid();
        data.getJSONObject("edges").getJSONObject("a").put("missing", 2);
        rejects(data);
        data = valid();
        data.getJSONObject("edges").put("missing", new JSONObject());
        rejects(data);
        data = valid();
        data.getJSONObject("aliases").put("bad", new org.json.JSONArray().put("missing"));
        rejects(data);
        data = valid();
        data.getJSONObject("types").put("missing", new org.json.JSONArray().put("dp"));
        rejects(data);
        data = valid();
        data.getJSONObject("parents").put("missing", new org.json.JSONArray().put("Central"));
        rejects(data);
        data = valid();
        data.getJSONObject("abbreviations").put("missing", new org.json.JSONArray().put("X"));
        rejects(data);
        data = valid();
        data.getJSONObject("abbreviations").put("a", new org.json.JSONArray().put(""));
        rejects(data);
    }

    @Test public void conflictingParentsAndTypesAreNotGrouped() throws Exception {
        RailNetwork network = NetworkLoader.parse(valid().toString());
        network.parents.get("a").add("Other");
        assertNull(network.parent("a"));
        network.parents.get("a").remove("Other");
        network.types.get("a").add("hp");
        assertNull(network.parent("a"));
        assertTrue(network.label("a").contains("flera uppgifter"));
    }
}
