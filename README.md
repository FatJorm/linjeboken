# Linjeboksrutter

Programmet söker vägar mellan trafikplatser i Europeiska järnvägsbyråns [RINF-register](https://www.era.europa.eu/domains/registers/era-knowledge-graph). Vägarna rangordnas efter summan av registrerade sträcklängder och visar de trafikplatser som finns i RINF-nätet. Trafikplatstyper hämtas separat ur de lokala linjeböckerna.

Utskriften visar uttryckliga beteckningar från linjeböckerna: **dp** (driftplats), **dpd** (driftplatsdel), **lp** (linjeplats), **hp** (hållplats) och **hst** (hållställe). Matchningen kräver både namn och trafikplatsförkortning. Om typen inte kan fastställas säkert anges detta i stället för en gissning. Flera olika beteckningar för samma plats visas tillsammans; kontrollera då källorna. Vissa driftplatser och driftplatsdelar anges endast med formatering i PDF:erna och identifieras därför inte automatiskt. Många hållplatser i linjeböckerna saknas dessutom i RINF-nätet och visas därför inte alls i rutterna.

Trafikplatsförkortningen från RINF visas inom parentes efter namnet när den finns i underlaget, före trafikplatstypen. Äldre RINF-cachefiler saknar förkortningar för visning; använd **Uppdatera RINF-data** för att hämta dem.

En infartssignal (`Infsi`) eller mellansignal (`Msi`) används också för att identifiera en driftplats (`dp`) när signalens trafikplatsförkortning entydigt kan kopplas till en trafikplats i samma linjebok, även om signalen har en bokstavsbeteckning eller platsens namn står på en egen rad. Trafikplatser mellan en infartssignal och en efterföljande utfartsblocksignal (`Ublsi`) i samma linjeboksriktning identifieras också som driftplatser. En angiven driftplatsgräns avbryter signalintervallet. Uttryckliga trafikplatstyper behålls i stället för en härledd `dp`. I GUI:t grupperas driftplatsdelar under sin driftplats när sambandet framgår entydigt på samma sida i linjeboken. Annars visas de utan gruppering; inga samband antas utifrån närhet eller namn. Driftplatser (`dp`) visas med fetstil. Uppslagets källsidor sparas i `linjebok_types.json`.

Driftplatsdelar kan också hämtas ur tydligt läsbara förteckningar i linjebokens avsnitt E. En trafikplats inom ett namngivet driftplatsavsnitt kan även identifieras som driftplatsdel när avsnittets slut framgår av en driftplatsgräns. Uttryckliga typer har företräde. En mellansignal kan tillhöra den överordnade driftplatsen och innebär inte att en driftplatsdel blir en egen driftplats.

Installera Python 3.10 eller senare med stöd för Tcl/Tk. På Linux kan även systempaketen för `venv` och Tkinter behöva installeras separat, exempelvis `python3-venv` och `python3-tk` på Ubuntu.

Kör installationsskriptet från projektmappen. På Windows:

```powershell
py -3 .\setup_env.py
```

På Linux och macOS:

```sh
python3 setup_env.py
```

Skriptet skapar eller återanvänder `.venv` och installerar beroendena. Starta sedan det grafiska gränssnittet på Windows med:

```powershell
.\.venv\Scripts\python.exe .\linjebok_gui.py
```

På Linux och macOS:

```sh
.venv/bin/python linjebok_gui.py
```

Du kan också använda kommandoradsverktyget (Windows):

```powershell
.\.venv\Scripts\python.exe .\linjebok_routes.py "Skövde C" "Göteborg C"
```

På Linux och macOS används i stället `.venv/bin/python linjebok_routes.py "Skövde C" "Göteborg C"`.

Gränssnittet använder Pythons inbyggda Tkinter och behöver inga ytterligare paket utöver `requirements.txt`.

## Android

Projektet i `android` är en separat Android-app med motsvarande sökning och utseende, anpassad för mobilskärm. Den fungerar på Android 8.0 och senare, inklusive Pixel 10a. Appen använder en inbyggd ögonblicksbild av RINF-nätet och linjeböckernas trafikplatstyper och fungerar utan internet. Hämtningsdatumet visas i resultatet. Den hämtar inte automatiskt uppdateringar och innehåller inte själva PDF-filerna.

Öppna `android` i Android Studio eller bygg på Windows med JDK 17 och Android SDK 35:

```powershell
cd android
.\gradlew.bat :app:assembleDebug
```

Den installerbara debug-versionen finns då i `android\app\build\outputs\apk\debug\app-debug.apk` räknat från projektroten. För att installera på en ansluten telefon med USB-felsökning aktiverad, kör från `android`-mappen:

```powershell
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

För att förnya offlineunderlaget, uppdatera först RINF-data och linjebokstyper i skrivbordsprogrammet. Kör sedan följande från projektroten och bygg appen på nytt:

```powershell
.\.venv\Scripts\python.exe .\android\export_data.py
```

Exporten kontrollerar att typcachen matchar de lokala PDF-filerna. Det nya underlaget installeras först när den ombyggda appen installeras på telefonen. Debug-APK:n är avsedd för lokal installation, inte publicering.

## Tester före push

Installera projektets pre-push-hook en gång per Git-klon, efter Python-installationen:

```powershell
.\.venv\Scripts\python.exe .\install_hooks.py
```

På Linux och macOS används `.venv/bin/python install_hooks.py`. Installationen respekterar `core.hooksPath` och skriver inte över en befintlig, annorlunda pre-push-hook. Om det redan finns en hook måste dess ägare integrera anropet till `run_tests.py` manuellt.

Vid varje `git push` körs Python-testerna och Androids JVM-baserade enhetstester. Ett misslyckat eller överhoppat test stoppar pushen. Python-GUI-testerna kräver en tillgänglig grafisk skärm (exempelvis Xvfb på en headless Linux-maskin). Android-testerna kräver JDK 17 och Android SDK 35; Gradle-wrappern hämtar vid behov sina byggberoenden. De kräver ingen ansluten telefon. Kör samma kontroll manuellt med:

```powershell
.\.venv\Scripts\python.exe .\run_tests.py
```

Hooken testar arbetskopians aktuella filer, inte nödvändigtvis innehållet i de commits som skickas. Git-hooks är lokala och kan kringgås med `git push --no-verify`; de ersätter inte serverbaserad CI. Android-gränssnittet körs inte i JVM-enhetstesterna och behöver även kontrolleras på enhet eller emulator.

Trafikplatsnätet lagras i `routes.json` för snabb inläsning i både gränssnittet och kommandoradsverktyget. Första gången, eller om en gammal cache har fel format, hämtas svenska sträckor från ERA:s publika RINF-tjänst via internet. Knappen **Uppdatera RINF-data** hämtar nya uppgifter; annars används den sparade filen även om registret har ändrats. Hämtningsdatumet visas i resultatet. Om uppdateringen misslyckas behålls den tidigare filen.

De lokala PDF-filerna i `Linjeböcker` behövs för trafikplatstyperna. Deras uttryckliga beteckningar och källsidor lagras i `linjebok_types.json`, som byggs om när PDF:erna ändras. Den första inläsningen efter en ändring kan ta en stund.

Avstånden är RINF:s längder mellan trafikplatser, avrundade till meter; de är inte restider. Sökningen använder registrerad normal körriktning. Sträckor som saknar namn, längd eller fullständig riktningsinformation utelämnas, och antalet visas. Ändringar i PDF-filerna påverkar inte RINF-nätet. Tidigare sökningar med högst 99 rutter återanvänds i minnet medan programmet körs.

Rutter som innehåller samma trafikplatser räknas som samma rutt även om ordningen skiljer sig eller de passerar olika driftplatsdelar (`dpd`). Den kortaste varianten visas med alla sina trafikplatser och sitt eget avstånd. Endast platser som entydigt har typen `dpd` undantas från jämförelsen; okända eller motstridiga typer räknas med. Trafikplatser jämförs med sina identiteter i RINF, inte bara med namnet.

I gränssnittet kontrolleras orterna medan du skriver. Saknade trafikplatser visas i rött; om flera trafikplatser matchar behöver du ange ett tydligare namn eller välja i listan.

Utelämna orterna för att få frågor interaktivt. Ortens namn kan vara ofullständigt, men om det matchar flera trafikplatser visas alternativen. Som standard visas den kortaste vägen; använd `--max-routes 0` för att söka utan gräns.

**Viktigt:** Resultatet är en kandidatväg i det tillgängliga RINF-underlaget, inte ett körbesked. Nätet kan sakna sträckor och trafikplatser. Sökningen verifierar inte att spår och växlar ansluter mellan två sträckor, vändningar, fordonskrav, tidtabeller eller avstängningar. Inte heller garanteras att alla trafikplatser i linjeböckerna visas. Kontrollera alltid mot aktuella järnvägsunderlag och trafikledningens beslut.
