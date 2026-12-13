package se.linjebok.rutter;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CancellationException;

final class RailNetwork {
    final Map<String, String> names = new HashMap<>();
    final Map<String, Set<String>> abbreviations = new HashMap<>();
    final Map<String, Set<String>> aliases = new HashMap<>();
    final Map<String, Map<String, Integer>> edges = new HashMap<>();
    final Map<String, Set<String>> types = new HashMap<>();
    final Map<String, Set<String>> parents = new HashMap<>();
    String fetchedAt = "";
    int skippedSections;

    static String normalize(String text) {
        return Normalizer.normalize(text.toLowerCase(Locale.ROOT), Normalizer.Form.NFKD)
                .replaceAll("\\p{M}+", "").replaceAll("[^a-z0-9]+", "");
    }

    static String placeKey(String text) {
        String key = normalize(text);
        if (key.endsWith("c") && key.length() > 1) {
            key = key.substring(0, key.length() - 1) + "central";
        }
        if (key.endsWith("scentral")) {
            key = key.substring(0, key.length() - "scentral".length()) + "central";
        }
        return key;
    }

    String resolve(String query) {
        String key = placeKey(query);
        Set<String> exact = aliases.getOrDefault(key, Collections.emptySet());
        if (exact.size() == 1) return exact.iterator().next();
        if (exact.size() > 1) throw new IllegalArgumentException("Flera trafikplatser matchar: " + display(exact));
        Set<String> matches = new HashSet<>();
        if (!key.isEmpty()) {
            for (Map.Entry<String, Set<String>> entry : aliases.entrySet()) {
                if (entry.getKey().contains(key)) matches.addAll(entry.getValue());
            }
        }
        if (matches.size() == 1) return matches.iterator().next();
        if (!matches.isEmpty()) throw new IllegalArgumentException("Flera trafikplatser matchar: " + display(matches));
        throw new IllegalArgumentException("Trafikplatsen finns inte i RINF-underlaget.");
    }

    private String display(Set<String> ids) {
        List<String> values = new ArrayList<>();
        for (String id : ids) values.add(names.get(id));
        Collections.sort(values);
        return String.join(", ", values);
    }

    String label(String id) {
        List<String> codes = new ArrayList<>(abbreviations.getOrDefault(id, Collections.emptySet()));
        Collections.sort(codes);
        String name = names.get(id) + (codes.isEmpty() ? "" : " (" + String.join(" / ", codes) + ")");
        Set<String> values = types.getOrDefault(id, Collections.emptySet());
        if (values.isEmpty()) return name + " (typ ej fastställd i linjeboken)";
        List<String> sorted = new ArrayList<>(values);
        Collections.sort(sorted);
        return name + " (" + String.join(" / ", sorted)
                + (sorted.size() > 1 ? ", flera uppgifter i linjeböckerna" : "") + ")";
    }

    String parent(String id) {
        Set<String> parentNames = parents.getOrDefault(id, Collections.emptySet());
        if (types.getOrDefault(id, Collections.emptySet()).equals(Collections.singleton("dpd"))
                && parentNames.size() == 1) return parentNames.iterator().next();
        return null;
    }

    long distance(List<String> path) {
        long result = 0;
        for (int i = 1; i < path.size(); i++) result += edges.get(path.get(i - 1)).get(path.get(i));
        return result;
    }

    private static int comparePaths(List<String> first, List<String> second) {
        for (int i = 0; i < Math.min(first.size(), second.size()); i++) {
            int comparison = first.get(i).compareTo(second.get(i));
            if (comparison != 0) return comparison;
        }
        return Integer.compare(first.size(), second.size());
    }

    private static final class Path {
        final List<String> nodes;
        final long distance;
        Path(List<String> nodes, long distance) {
            this.nodes = nodes;
            this.distance = distance;
        }
    }

    private static final Comparator<Path> PATH_ORDER = (a, b) -> {
        int comparison = Long.compare(a.distance, b.distance);
        return comparison != 0 ? comparison : comparePaths(a.nodes, b.nodes);
    };

    private List<String> shortest(String origin, String destination, Set<String> blockedNodes,
                                  Set<List<String>> blockedEdges) {
        PriorityQueue<Path> queue = new PriorityQueue<>(PATH_ORDER);
        Map<String, Path> best = new HashMap<>();
        Path start = new Path(Collections.singletonList(origin), 0);
        queue.add(start);
        best.put(origin, start);
        while (!queue.isEmpty()) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException();
            Path current = queue.remove();
            String node = current.nodes.get(current.nodes.size() - 1);
            if (best.get(node) != current) continue;
            if (node.equals(destination)) return current.nodes;
            for (String next : new TreeSet<>(edges.getOrDefault(node, Collections.emptyMap()).keySet())) {
                if (blockedNodes.contains(next) || blockedEdges.contains(Arrays.asList(node, next))) continue;
                List<String> nodes = new ArrayList<>(current.nodes);
                nodes.add(next);
                Path candidate = new Path(nodes, current.distance + edges.get(node).get(next));
                if (!best.containsKey(next) || PATH_ORDER.compare(candidate, best.get(next)) < 0) {
                    best.put(next, candidate);
                    queue.add(candidate);
                }
            }
        }
        return null;
    }

    List<List<String>> findRoutes(String origin, String destination, int limit) {
        if (limit < 1) throw new IllegalArgumentException("Antalet rutter måste vara minst 1.");
        List<String> first = shortest(origin, destination, Collections.emptySet(), Collections.emptySet());
        if (first == null) return Collections.emptyList();
        List<List<String>> accepted = new ArrayList<>();
        Set<List<String>> acceptedSet = new HashSet<>();
        Set<List<String>> candidateSet = new HashSet<>();
        PriorityQueue<Path> candidates = new PriorityQueue<>(PATH_ORDER);
        Set<Set<String>> seen = new HashSet<>();
        List<List<String>> result = new ArrayList<>();
        List<String> current = first;
        while (current != null) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException();
            accepted.add(current);
            acceptedSet.add(current);
            Set<String> signature = new HashSet<>();
            for (String id : current) {
                if (!types.getOrDefault(id, Collections.emptySet()).equals(Collections.singleton("dpd"))) {
                    signature.add(id);
                }
            }
            if (seen.add(signature)) {
                result.add(current);
                if (result.size() > limit) break;
            }
            for (int index = 0; index < current.size() - 1; index++) {
                List<String> root = current.subList(0, index + 1);
                Set<List<String>> blockedEdges = new HashSet<>();
                for (List<String> path : accepted) {
                    if (path.size() > index + 1 && path.subList(0, index + 1).equals(root)) {
                        blockedEdges.add(Arrays.asList(path.get(index), path.get(index + 1)));
                    }
                }
                List<String> spur = shortest(root.get(root.size() - 1), destination,
                        new HashSet<>(root.subList(0, root.size() - 1)), blockedEdges);
                if (spur != null) {
                    List<String> candidate = new ArrayList<>(root.subList(0, root.size() - 1));
                    candidate.addAll(spur);
                    if (!acceptedSet.contains(candidate) && candidateSet.add(candidate)) {
                        candidates.add(new Path(candidate, distance(candidate)));
                    }
                }
            }
            if (candidates.isEmpty()) {
                current = null;
            } else {
                current = candidates.remove().nodes;
                candidateSet.remove(current);
            }
        }
        return result;
    }
}
