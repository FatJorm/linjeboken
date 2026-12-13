package se.linjebok.rutter;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.text.InputType;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.InputMethodManager;
import android.content.Context;
import android.widget.ArrayAdapter;
import android.widget.AutoCompleteTextView;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONException;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.TreeSet;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String TAG = "Linjebok";
    private static final int NAVY = Color.rgb(18, 36, 58);
    private static final int TEXT = Color.rgb(23, 38, 61);
    private static final int MUTED = Color.rgb(82, 100, 122);
    private static final int BLUE = Color.rgb(21, 89, 160);
    private static final int BACKGROUND = Color.rgb(243, 245, 248);
    private static final int BORDER = Color.rgb(220, 227, 235);
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private RailNetwork network;
    private AutoCompleteTextView origin;
    private AutoCompleteTextView destination;
    private EditText limit;
    private Button search;
    private TextView status;
    private LinearLayout results;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(NAVY);
        getWindow().setNavigationBarColor(BACKGROUND);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        buildUi();
        executor.execute(() -> {
            try {
                RailNetwork loaded = NetworkLoader.load(getAssets());
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    network = loaded;
                    List<String> names = new ArrayList<>(new TreeSet<>(loaded.names.values()));
                    ArrayAdapter<String> adapter = new ArrayAdapter<>(this,
                            android.R.layout.simple_dropdown_item_1line, names);
                    origin.setAdapter(adapter);
                    destination.setAdapter(adapter);
                    search.setEnabled(true);
                    status.setText("Redo: " + names.size() + " trafikplatser inlästa.");
                    showMessage("Välj två trafikplatser och sök för att visa möjliga rutter.");
                });
            } catch (IOException | JSONException | RuntimeException error) {
                Log.e(TAG, "Kunde inte läsa dataunderlaget", error);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    status.setText("Kunde inte läsa dataunderlaget.");
                    showMessage("Fel vid inläsning: " + error.getMessage());
                });
            }
        });
    }

    private int dp(float value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable background(int color, int radius, int stroke) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(radius));
        if (stroke != 0) drawable.setStroke(dp(1), stroke);
        return drawable;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextColor(color);
        view.setTextSize(size);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private void pad(View view, int horizontal, int vertical) {
        view.setPadding(dp(horizontal), dp(vertical), dp(horizontal), dp(vertical));
    }

    private void buildUi() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BACKGROUND);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        LinearLayout page = column();
        scroll.addView(page);
        setContentView(scroll);

        LinearLayout header = column();
        header.setBackgroundColor(NAVY);
        pad(header, 24, 22);
        header.addView(text("LINJEBOK  /  RUTTPLANERARE", 11, Color.rgb(156, 184, 210), true));
        TextView title = text("Hitta rätt väg på järnvägen", 24, Color.WHITE, true);
        title.setPadding(0, dp(7), 0, dp(5));
        header.addView(title);
        header.addView(text("Utforska trafikplatser och jämför sträckor efter avstånd.",
                14, Color.rgb(193, 208, 223), false));
        page.addView(header);

        LinearLayout body = column();
        pad(body, 16, 16);
        page.addView(body);
        LinearLayout card = column();
        card.setBackground(background(Color.WHITE, 10, BORDER));
        pad(card, 18, 18);
        body.addView(card);
        card.addView(text("Planera din rutt", 19, TEXT, true));
        TextView subtitle = text("Ange trafikplatsens namn eller förkortning.", 13, MUTED, false);
        subtitle.setPadding(0, dp(3), 0, dp(16));
        card.addView(subtitle);
        origin = stationField(card, "FRÅN");
        destination = stationField(card, "TILL");
        TextView limitLabel = text("MAX ANTAL RUTTER", 12, MUTED, true);
        limitLabel.setPadding(0, dp(6), 0, dp(4));
        card.addView(limitLabel);
        limit = new EditText(this);
        limit.setSingleLine(true);
        limit.setInputType(InputType.TYPE_CLASS_NUMBER);
        limit.setText("1");
        limit.setTextColor(TEXT);
        limit.setTextSize(16);
        limit.setBackground(background(Color.WHITE, 6, BORDER));
        pad(limit, 12, 10);
        card.addView(limit, new LinearLayout.LayoutParams(dp(110), -2));
        search = new Button(this);
        search.setText("Sök rutter");
        search.setAllCaps(false);
        search.setTextSize(16);
        search.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        search.setTextColor(Color.WHITE);
        search.setBackgroundTintList(ColorStateList.valueOf(BLUE));
        search.setEnabled(false);
        search.setOnClickListener(v -> search());
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(-1, dp(52));
        buttonParams.topMargin = dp(15);
        card.addView(search, buttonParams);

        TextView section = text("Rutter", 20, TEXT, true);
        section.setPadding(0, dp(20), 0, dp(4));
        body.addView(section);
        status = text("Läser in data…", 13, MUTED, false);
        status.setPadding(0, 0, 0, dp(8));
        body.addView(status);
        results = column();
        results.setBackground(background(Color.WHITE, 10, BORDER));
        pad(results, 18, 18);
        body.addView(results);
        TextView warning = text("RINF-nätet kan vara ofullständigt. Kontrollera spårförbindelser "
                + "och trafikbeslut separat; detta är inget körbesked.", 12, MUTED, false);
        warning.setPadding(0, dp(16), 0, dp(12));
        body.addView(warning);
        showMessage("Läser in offlineunderlaget…");
    }

    private AutoCompleteTextView stationField(LinearLayout card, String label) {
        TextView caption = text(label, 12, MUTED, true);
        caption.setPadding(0, 0, 0, dp(4));
        card.addView(caption);
        AutoCompleteTextView field = new AutoCompleteTextView(this);
        field.setSingleLine(true);
        field.setThreshold(1);
        field.setTextSize(16);
        field.setTextColor(TEXT);
        field.setHint("Namn eller förkortning");
        field.setContentDescription(label.equals("FRÅN") ? "Från trafikplats" : "Till trafikplats");
        field.setBackground(background(Color.WHITE, 6, BORDER));
        pad(field, 12, 12);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.bottomMargin = dp(14);
        card.addView(field, params);
        return field;
    }

    private void showMessage(String message) {
        results.removeAllViews();
        results.addView(text(message, 14, MUTED, false));
    }

    private void search() {
        if (network == null) return;
        final String from;
        final String to;
        final int max;
        origin.setError(null);
        destination.setError(null);
        limit.setError(null);
        try {
            from = network.resolve(origin.getText().toString().trim());
        } catch (IllegalArgumentException error) {
            origin.setError(error.getMessage());
            return;
        }
        try {
            to = network.resolve(destination.getText().toString().trim());
        } catch (IllegalArgumentException error) {
            destination.setError(error.getMessage());
            return;
        }
        try {
            max = Integer.parseInt(limit.getText().toString());
            if (max < 1 || max > 5000) throw new NumberFormatException();
        } catch (NumberFormatException error) {
            limit.setError("Ange ett antal mellan 1 och 5000.");
            return;
        }
        ((InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE))
                .hideSoftInputFromWindow(origin.getWindowToken(), 0);
        search.setEnabled(false);
        status.setText("Söker efter möjliga rutter…");
        showMessage("Söker i offlineunderlaget…");
        executor.execute(() -> {
            try {
                List<List<String>> routes = network.findRoutes(from, to, max);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    search.setEnabled(true);
                    renderRoutes(from, to, routes, max);
                });
            } catch (RuntimeException error) {
                Log.e(TAG, "Sökningen misslyckades", error);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    search.setEnabled(true);
                    status.setText("Sökningen misslyckades.");
                    showMessage("Fel vid sökning: " + error.getMessage());
                });
            }
        });
    }

    private void renderRoutes(String from, String to, List<List<String>> routes, int max) {
        results.removeAllViews();
        if (routes.isEmpty()) {
            status.setText("Ingen väg hittades.");
            showMessage("Ingen väg hittades mellan " + network.names.get(from) + " och "
                    + network.names.get(to) + " i RINF-underlaget. Även sträckor kan saknas.");
            return;
        }
        boolean truncated = routes.size() > max;
        List<List<String>> shown = truncated ? routes.subList(0, max) : routes;
        status.setText(truncated ? "Visar " + max + " rutter; fler kan finnas."
                : "Hittade " + shown.size() + " kandidatvägar.");
        results.addView(text(network.names.get(from) + "  →  " + network.names.get(to), 18, TEXT, true));
        for (int i = 0; i < shown.size(); i++) {
            List<String> route = shown.get(i);
            TextView heading = text(String.format(Locale.ROOT, "Rutt %d  ·  %.3f km",
                    i + 1, network.distance(route) / 1000.0), 16, BLUE, true);
            heading.setPadding(0, dp(18), 0, dp(8));
            results.addView(heading);
            for (int index = 0; index < route.size();) {
                String id = route.get(index);
                String parent = network.parent(id);
                if (parent == null) {
                    boolean bold = network.types.getOrDefault(id, Collections.emptySet()).contains("dp");
                    TextView place = text("●   " + network.label(id), 14, TEXT, bold);
                    place.setPadding(dp(4), dp(3), 0, dp(3));
                    results.addView(place);
                    index++;
                } else {
                    TextView parentView = text("◆  " + parent + " driftplats", 14, BLUE, true);
                    parentView.setPadding(dp(4), dp(6), 0, dp(3));
                    results.addView(parentView);
                    int end = index + 1;
                    while (end < route.size() && parent.equals(network.parent(route.get(end)))) end++;
                    while (index < end) {
                        TextView child = text((index == end - 1 ? "└─  " : "├─  ")
                                + network.label(route.get(index)), 14, TEXT, false);
                        child.setPadding(dp(20), dp(3), 0, dp(3));
                        results.addView(child);
                        index++;
                    }
                }
            }
        }
        String summary = truncated ? "Fler rutter kan finnas — höj maxantalet för att se fler."
                : "Totalt " + shown.size() + " kandidatvägar.";
        TextView detail = text(summary + "\n\nRINF-data hämtade " + network.fetchedAt + "; "
                + network.skippedSections + " sträckor saknar nödvändiga uppgifter och ingår inte. "
                + "Nätet kan vara ofullständigt; hållplatser som saknas i RINF visas inte. "
                + "Kontrollera spårförbindelser och trafikbeslut separat.", 12, MUTED, false);
        detail.setPadding(0, dp(18), 0, 0);
        results.addView(detail);
    }

    @Override protected void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }
}
