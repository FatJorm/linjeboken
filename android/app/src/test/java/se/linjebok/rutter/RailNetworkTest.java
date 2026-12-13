package se.linjebok.rutter;

import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

import static org.junit.Assert.*;

public class RailNetworkTest {
    private static void edge(RailNetwork network, String from, String to, int metres) {
        network.names.put(from, from);
        network.names.put(to, to);
        network.edges.computeIfAbsent(from, ignored -> new HashMap<>()).put(to, metres);
    }

    @Test public void skipsDriftplatsdelVariantsBeforeLimit() {
        RailNetwork network = new RailNetwork();
        edge(network, "a", "b", 1);
        edge(network, "b", "d", 1);
        edge(network, "a", "c", 2);
        edge(network, "c", "d", 2);
        edge(network, "a", "e", 3);
        edge(network, "e", "d", 3);
        network.types.put("b", Collections.singleton("dpd"));
        network.types.put("c", Collections.singleton("dpd"));
        List<List<String>> routes = network.findRoutes("a", "d", 1);
        assertEquals(Arrays.asList(Arrays.asList("a", "b", "d"), Arrays.asList("a", "e", "d")), routes);
        assertEquals(2, network.distance(routes.get(0)));
        network.types.put("b", new HashSet<>(Arrays.asList("dpd", "hp")));
        assertEquals(Arrays.asList("a", "b", "d"), network.findRoutes("a", "d", 1).get(0));
        assertEquals(Arrays.asList("a", "c", "d"), network.findRoutes("a", "d", 1).get(1));
    }

    @Test public void resolvesAbbreviationsAndCentralAliases() {
        RailNetwork network = new RailNetwork();
        network.names.put("a", "Göteborgs Central");
        network.aliases.put("goteborgcentral", Collections.singleton("a"));
        network.aliases.put("g", Collections.singleton("a"));
        assertEquals("a", network.resolve("Göteborg C"));
        assertEquals("a", network.resolve("G"));
        try {
            network.resolve("Saknas");
            fail("Missing station must be reported");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("finns inte"));
        }
    }

    @Test public void ambiguityNoRouteSamePlaceAndInvalidLimits() {
        RailNetwork network = new RailNetwork();
        edge(network, "a", "b", 100);
        network.names.put("c", "Charlie");
        network.aliases.put("shared", new HashSet<>(Arrays.asList("a", "c")));
        try {
            network.resolve("shared");
            fail("Ambiguous station must be reported");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Flera"));
        }
        assertEquals(Collections.emptyList(), network.findRoutes("b", "a", 1));
        assertEquals(Collections.singletonList(Collections.singletonList("a")), network.findRoutes("a", "a", 1));
        try {
            network.findRoutes("a", "b", 0);
            fail("Invalid limit must be rejected");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("minst 1"));
        }
    }

    @Test public void bundledSnapshotMatchesDesktopGoteborgSkovdeRoutes() throws Exception {
        String data = new String(Files.readAllBytes(Paths.get("src", "main", "assets", "network.json")),
                StandardCharsets.UTF_8);
        RailNetwork network = NetworkLoader.parse(data);
        String from = network.resolve("Göteborg C");
        String to = network.resolve("Skövde");
        List<List<String>> routes = network.findRoutes(from, to, 2);
        assertTrue(routes.size() >= 2);
        assertEquals(143999, network.distance(routes.get(0)));
        assertEquals(179014, network.distance(routes.get(1)));
        List<String> first = new ArrayList<>();
        for (String id : routes.get(0)) first.add(network.names.get(id));
        assertTrue(first.contains("Sävenäs rangerbangård"));
        assertEquals("dpd", network.types.get(routes.get(0).get(0)).iterator().next());
        List<String> second = new ArrayList<>();
        for (String id : routes.get(1)) second.add(network.names.get(id));
        assertTrue(second.contains("Borås central"));
        assertTrue(network.fetchedAt.length() > 0);
    }

    private static void enumerate(RailNetwork network, List<String> path, String destination,
                                  List<List<String>> found) {
        String current = path.get(path.size() - 1);
        if (current.equals(destination)) {
            found.add(new ArrayList<>(path));
            return;
        }
        for (String next : network.edges.getOrDefault(current, Collections.emptyMap()).keySet()) {
            if (!path.contains(next)) {
                path.add(next);
                enumerate(network, path, destination, found);
                path.remove(path.size() - 1);
            }
        }
    }

    @Test public void shortestUniqueRoutesMatchExhaustiveSmallGraphs() {
        Random random = new Random(42);
        List<String> nodes = Arrays.asList("a", "b", "c", "d", "e", "f");
        for (int graph = 0; graph < 80; graph++) {
            RailNetwork network = new RailNetwork();
            for (String from : nodes) for (String to : nodes) {
                if (!from.equals(to) && random.nextDouble() < 0.3) edge(network, from, to, random.nextInt(5) + 1);
            }
            network.types.put("c", Collections.singleton("dpd"));
            List<List<String>> all = new ArrayList<>();
            enumerate(network, new ArrayList<>(Collections.singletonList("a")), "f", all);
            all.sort((first, second) -> {
                int comparison = Long.compare(network.distance(first), network.distance(second));
                if (comparison != 0) return comparison;
                for (int i = 0; i < Math.min(first.size(), second.size()); i++) {
                    comparison = first.get(i).compareTo(second.get(i));
                    if (comparison != 0) return comparison;
                }
                return Integer.compare(first.size(), second.size());
            });
            List<List<String>> expected = new ArrayList<>();
            Set<Set<String>> seen = new HashSet<>();
            for (List<String> path : all) {
                Set<String> signature = new HashSet<>(path);
                signature.remove("c");
                if (seen.add(signature)) expected.add(path);
            }
            assertEquals(expected, network.findRoutes("a", "f", Math.max(1, expected.size() + 1)));
        }
    }
}
