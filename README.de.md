# Cosori Airfryer für Home Assistant

[English](README.md) · **Deutsch**

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)

![Cosori Airfryer für Home Assistant](docs/images/banner.svg)

Integration für Cosori-Heißluftfritteusen aus der **VeSync-App** – gebaut und getestet für die **Cosori Dual Blaze TwinFry 10 L (CAF-TF101S)** mit zwei Körben. Andere Cosori-Fritteusen, die [pyvesync](https://github.com/webdjoe/pyvesync) kennt (CAF-TF102S, Turbo Tower Pro Smart CAF-DC111S/DC113S/DC123S, CS137/CS158, CS358, TurboBlaze, Dual Blaze), funktionieren mit derselben Integration und bekommen in der Dashboard-Karte ihre eigene Zeichnung.

> Die Fritteuse hat keine lokale Schnittstelle; sie spricht nur mit der VeSync-Cloud. Die Integration nutzt deshalb dein VeSync-Konto (Cloud-Polling: 15 s während des Garens, sonst 60 s).

![Dashboard-Karte beim Garen mit Sync](docs/images/garen-sync.png)

## Video

| Die Integration | Update 0.7: jedes Modell | Update 0.8: Gerichte |
|---|---|---|
| [![Video: Cosori TwinFry in Home Assistant (YouTube)](docs/images/video.jpg)](https://youtu.be/GIRd9z8hS3Y) | [![Video: Jede Cosori-Fritteuse in Home Assistant – Update 0.7 (YouTube)](docs/images/video-update.jpg)](https://youtu.be/Bi9EvaMAm6U) | [![Video: Airfryer-Lieblingsgerichte mit einem Tipp – Update 0.8 (YouTube)](docs/images/video-gerichte.jpg)](https://youtu.be/AJ0slX3W0qM) |
| ▶ **[Auf YouTube ansehen](https://youtu.be/GIRd9z8hS3Y)** (5 Min.): Installation, Dashboard-Karte, Sync & Match, Zeitplan und Live-Aktivität am echten Gerät. · [Short](https://youtube.com/shorts/IZ2gLCG4rW4) | ▶ **[Auf YouTube ansehen](https://youtu.be/Bi9EvaMAm6U)** (2 Min.): alle Modelle in der Karte, Modellauswahl im Karten-Editor, Turbo Tower Pro Smart. · [Short](https://youtube.com/shorts/n0ahAuP3Y5Q) | ▶ **[Auf YouTube ansehen](https://youtu.be/AJ0slX3W0qM)** (2 Min.): Gerichte für beide Körbe speichern, Körbe tauschen, Übernehmen für den Wecker, Schüttel-Erinnerung, Nutzung im Pop-up. · [Short](https://youtube.com/shorts/jqiUTPjZgCM) |

## So funktioniert's

![Fritteuse → VeSync-Cloud → Home Assistant → Handy](docs/images/how-it-works.svg)

## Inhalt

- [Video](#video) · [Einrichtung](#einrichtung) · [Entitäten](#entitäten-twinfry) · [Zeitplan](#zeitplan-später-starten) · [Push & Live-Aktivität](#push-benachrichtigungen-pro-korb) · [Dashboard-Karte](#dashboard-karte) · [Gerichte](#gerichte-beide-körbe) · [Schüttel-Erinnerung](#schüttel-erinnerung) · [Dienste & Beispiele](#dienste) · [Fehlersuche](#fehlersuche)

## Einrichtung

1. HACS → Benutzerdefinierte Repositories → `https://github.com/dr-apple/ha-cosori-airfryer` (Typ *Integration*) hinzufügen und installieren.
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → *Integration hinzufügen* → **Cosori Airfryer**, mit E-Mail und Passwort aus der VeSync-App anmelden (Ländercode z. B. `DE`).

## Entitäten (TwinFry)

| Entität | Beschreibung |
|---|---|
| `sensor.…_korb_1_status` / `korb_2_status` | Bereit, Gart, Pausiert, Korb herausgezogen, Fertig, Wartet (Sync) … |
| `sensor.…_korb_N_restzeit` | Restzeit bis zum Ende (inkl. Sync-Wartezeit) |
| `sensor.…_korb_N_fertig_um` | Uhrzeit, zu der der Korb fertig ist |
| `sensor.…_korb_N_programm` | Heißluft, Braten, Backen, Grillen, Aufwärmen, Trocknen |
| `sensor.…_korb_N_solltemperatur` / `eingestellte_garzeit` | aktuelle Einstellung |
| `binary_sensor.…_korb_N_gart` | an, solange der Korb heizt/gart |
| `sensor.…_aktiver_korb` | Korb 1, Korb 2, Ganzer Korb, Beide (Sync) |
| `binary_sensor.…_cloud_verbindung` | Fritteuse in der VeSync-Cloud online |
| `select.…_start_korb` („Korb“) | Korb, der bearbeitet/gestartet wird: Korb 1 (links), Korb 2 (rechts), Ganzer Korb |
| `select.…_start_programm` / `number.…_start_temperatur` / `number.…_start_garzeit` | Einstellungen **des gewählten Korbs** (jeder Korb hat eigene, sie bleiben über Neustarts erhalten); Programmwechsel setzt die App-Standardwerte |
| `switch.…_sync` | **Sync**: jeder Korb mit eigenen Einstellungen, beide werden gleichzeitig fertig |
| `switch.…_match` | **Match**: Korb 2 übernimmt die Einstellungen von Korb 1 |
| `button.…_garen_starten` | startet mit den obigen Einstellungen |
| `button.…_korb_1_beenden` / `korb_2_beenden` / `alles_beenden` | beendet den Garvorgang |

Programme und Grenzen beim CAF-TF101S:

| Programm | Temperatur | Zeit |
|---|---|---|
| Heißluft (`airfry`) | 120–205 °C | 1–60 min |
| Braten (`roast`) | 120–205 °C | 1–240 min |
| Backen (`bake`) | 80–205 °C | 1–240 min |
| Grillen (`grill`) | 205–240 °C | 1–30 min |
| Aufwärmen (`reheat`) | 40–205 °C | 1–60 min |
| Trocknen (`dry`) | 35–95 °C | 30 min–48 h (30-min-Schritte) |

Pausieren geht beim TwinFry nicht über die Cloud – Korb herausziehen pausiert, wieder einschieben setzt fort (Status „Korb herausgezogen“).
Ohne Sync/Match startet „Garen starten“ nur den gewählten Korb. Sync und Match nutzen denselben `startMultiCook`-Befehl, den pyvesync am CAF-DC111S verifiziert hat; die Integration schaltet ihn für die TwinFry frei.

## Zeitplan (später starten)

Die TwinFry kennt über die Cloud keinen Startzeitpunkt, deshalb plant Home Assistant den Start:

| Entität | Beschreibung |
|---|---|
| `datetime.…_geplante_zeit` | Uhrzeit des Plans (Standard: nächster Tag 09:00) |
| `select.…_geplante_zeit_ist` | **Startzeit** oder **Fertig-Zeit** (dann wird die Garzeit abgezogen) |
| `switch.…_zeitplan_aktiv` | einschalten = planen; die aktuellen Einstellungen (Korb, Programm, Sync/Match …) werden dabei eingefroren |
| `sensor.…_geplanter_start` | wann tatsächlich gestartet wird |

Der Plan übersteht Neustarts. Verpasst HA den Start um mehr als 10 Minuten, wird er verworfen und eine Benachrichtigung erstellt. Dienste: `cosori_airfryer.schedule_start` (`time`, `type: start|finish`) und `cosori_airfryer.cancel_schedule`.

> Lebensmittel, die stundenlang im Korb warten, bitte entsprechend wählen (Kühlkette).

## Push-Benachrichtigungen pro Korb

*Einstellungen → Geräte & Dienste → Cosori Airfryer → Konfigurieren.* Alles ist dort einstellbar (auch die [Live-Aktivität](#live-aktivität-auf-dem-sperrbildschirm)):

| Einstellung | Bedeutung |
|---|---|
| Benachrichtigungen senden | Hauptschalter (Standard: aus) |
| Benachrichtigungsdienst | z. B. `notify.mobile_app_mein_handy` oder eine Notify-Gruppe; leer = Meldung in der HA-Seitenleiste |
| Eine Meldung pro Korb … | Werden die Körbe zu **unterschiedlichen Zeiten** fertig, meldet sich jeder Korb einzeln („Korb 1 ist fertig. Korb 2 läuft noch 20 min.“) |
| Eine Meldung, wenn beide gleichzeitig fertig werden | eine gemeinsame Meldung („Beide Körbe sind fertig.“), auch wenn nur ein Korb benutzt wurde |
| Toleranz (min) | liegen die Fertigzeiten näher beieinander, gelten sie als gleichzeitig (Standard 1) |
| Für Korb 1 / Korb 2 melden | pro Korb abschaltbar |

Von Hand beendete Körbe (Taste „beenden“) lösen keine Meldung aus. Die TwinFry hat einen gemeinsamen Auszug für beide Körbe: Herausziehen meldet „Korb raus“ auch für einen Korb, der gerade nicht gart – das wird ignoriert. Die Texte sind Deutsch oder Englisch (je nach HA-Sprache).

| Zeiten laufen auseinander | Gleichzeitig fertig | Einstellungen |
|---|---|---|
| <img src="docs/images/push-auseinander.png" alt="Zwei Meldungen, eine pro Korb" width="300"> | <img src="docs/images/push-gleichzeitig.png" alt="Eine gemeinsame Meldung" width="300"> | <img src="docs/images/push-einstellungen.png" alt="Einstellungsdialog" width="300"> |

*Illustrationen der Meldungen und des Dialogs (Beispieltexte der Integration).*

### Live-Aktivität auf dem Sperrbildschirm

Mit **„Live-Aktivität auf dem Sperrbildschirm“** in denselben Einstellungen zeigt das iPhone (iOS 17.2+, HA-App mit Live-Aktivitäten) bzw. Android 16 während des Garens eine Live-Aktivität:

- **pro Korb** eine eigene, bei **Sync, Match oder ganzem Korb** eine gemeinsame („Korb 1 + 2“)
- **Countdown** bis „fertig um“ und **Fortschrittsbalken**; pausiert sie (z. B. Korb raus), stehen dort Programm, Temperatur und Status (iOS zeigt während des Countdowns nur die Zeit)
- am Ende wird sie **grün mit Ton** („Korb 1 ist fertig. Korb 2 läuft noch 20 min.“) und verschwindet nach 10 Minuten; diese Meldung ersetzt dann die normale Push-Meldung
- von Hand beendet → sie verschwindet sofort

![Live-Aktivität: ein Korb gart, Sync gemeinsam, fertig in Grün](docs/images/live-aktivitaet.png)

Ziel ist der Benachrichtigungsdienst von oben; er muss ein Notify-Dienst der Home-Assistant-App sein (`notify.mobile_app_…` oder eine Notify-Gruppe aus solchen). Aktualisiert wird nur bei Änderungen bzw. höchstens einmal pro Minute für den Balken – iOS drosselt häufigere Updates.

## Dashboard-Karte

Die Integration bringt eine eigene Karte mit (wird automatisch geladen, keine Ressource nötig): eine Zeichnung deiner Fritteuse mit live überlagertem Bedienfeld. Das Modell wird automatisch erkannt; jede Fritteuse, die pyvesync kennt, hat ihre eigene Zeichnung:

![Alle unterstützten Modelle in der Karte](docs/images/modelle.jpg)

| Zeichnung (`model:`) | Modelle |
|---|---|
| `twinfry` | Dual Blaze TwinFry CAF-TF101S, CAF-TF102S (zwei Körbe, ganzer Korb) |
| `turbotower` | Turbo Tower Pro Smart CAF-DC111S, CAF-DC113S, CAF-DC123S (zwei Schubladen übereinander) |
| `dualblaze` | Dual Blaze 6,8 Qt CAF-P583S |
| `turboblaze` | TurboBlaze 6 Qt CAF-DC601S |
| `cs158` | Smart / Pro / Pro Gen 2 5,8 Qt CS158, CS137 (auch CS159/168/169) |
| `cs358` | Pro II 5,8 Qt CS358 |

Bei Fritteusen mit einem Korb werden die Korb-, Sync- und Match-Tasten ausgeblendet. Alle Zeichnungen sind selbst gezeichnet (keine Herstellerfotos).

![Bedienung: Korb 2 wählen, Backen, Temperatur und Zeit anpassen, starten](docs/images/bedienung.gif)

```yaml
type: custom:cosori-airfryer-card
# device_id: …   # optional, sonst die erste Cosori-Fritteuse
# model: turbotower   # optional, sonst aus dem Gerät erkannt
# image: /local/meine-fritteuse.jpg   # optional eigenes Bild (Frontansicht, 4:3)
```

Alle Optionen lassen sich auch im Karten-Editor einstellen (Fritteuse, Modell, eigenes Bild).

In einem Pop-up (bubble-card, browser_mod, Dialog) klappt die Karte ihre Ansichten – Bedienansicht, Zeitplan, Gerichte, Gericht-Editor – **unter sich auf** (nochmal tippen oder ✕ klappt zu) statt sie über der Seite zu öffnen, damit ein Tipp das Pop-up nicht schließt. Erzwingen mit `inline: true` bzw. `inline: false`.

- **Display** zeigt beim Garen Temperatur und Restzeit (läuft sekündlich mit), sonst die Start-Einstellungen.
- **Pfeile** links/rechts: Temperatur bzw. Garzeit ändern.
- **Programme** (Heißluft … Trocknen) antippen = Programm wählen.
- **KORB 1 / GANZER KORB / KORB 2** = Korb wählen (Pfeile und Programme gelten für diesen Korb); ein garender Korb leuchtet.
- **SYNC / MATCH** wie am Gerät ein- und ausschalten (nochmal tippen = aus).
- **⏰ Zeitplan** auf der Schublade: Start- oder Fertig-Zeit wählen und planen; ist ein Start geplant, zeigt die Taste „Startet morgen 09:00“.
- **▶︎** startet (zweimal tippen zur Bestätigung), während des Garens beendet er den gewählten Korb. **⏻** beendet alles (zweimal tippen).
- Auf der Schublade: Status, Restzeit, Fortschritt und „fertig um“ je Korb; antippen öffnet die Details.
- Ist die Karte schmaler als 640 px (z. B. Handy oder Spaltenansicht), öffnet ein Tipp aufs Bild eine große Bedienansicht mit herangezoomtem Bedienfeld.

| Bereit (Einstellungen pro Korb) | Start planen | Handy |
|---|---|---|
| <img src="docs/images/karte.png" alt="Karte im Ruhezustand" width="340"> | <img src="docs/images/zeitplan.png" alt="Zeitplan-Fenster" width="340"> | <img src="docs/images/handy.png" alt="Bedienansicht auf dem Handy" width="180"> |

## Gerichte (beide Körbe)

Speichere, was du oft machst – beide Körbe mit Zutat, Programm, Temperatur und Zeit – und starte es mit einem Tipp: in der Karte unter **🍽 Gerichte**, mit den Gericht-Tasten oder der Aktion `start_dish`.

| Gerichte in der Karte | Gericht bearbeiten |
|---|---|
| <img src="docs/images/gerichte.png" alt="Gespeicherte Gerichte" width="360"> | <img src="docs/images/gericht-bearbeiten.png" alt="Gericht bearbeiten" width="360"> |

- **Speichern, was du eingestellt hast:** Stell das Bedienfeld wie gewohnt ein und tippe auf **💾 Speichern** statt auf Start – oder starte, dann fragt die Karte, ob du es als Gericht speichern willst (abschalten mit *Nicht mehr fragen* oder `ask_save: false` in der Karte; sie fragt nicht, wenn ein gespeichertes Gericht schon genau diese Einstellungen hat). Du ergänzt nur Name und Zutat.
- **Sync:** beide Körbe werden gleichzeitig fertig. Jeder Korb wartet *längste Zeit minus eigene*: Pommes 16 Min. + Hähnchen 40 Min. → das Hähnchen startet sofort, die Pommes nach 24 Min. Die Integration berechnet nur die Verzögerung; das Halten übernimmt das eigene Sync der Fritteuse (wie beim Drücken von Sync am Gerät), deshalb übersteht es auch einen Neustart von Home Assistant. Ohne Sync starten beide Körbe sofort.
- **⤵ Übernehmen ohne Start:** lädt das Gericht in die Start-Einstellungen (Bedienfeld, Start-Taste), ohne zu starten – z. B. für einen geplanten Start oder eine Wecker-Automation. Ein aktiver Plan übernimmt die neuen Werte sofort. Ein Gericht mit zwei Körben ohne Sync wird als „beide“ geladen (beide starten gleichzeitig). Aktion: `cosori_airfryer.apply_dish` (gleiche Felder wie `start_dish`).
- **Einzelner Korb aus einem Gericht:** ▶ Korb 1 / ▶ Korb 2 startet nur diesen Korb mit seinen gespeicherten Einstellungen. Ein einzelner Korb ist keine eigene Preset-Art – er gehört immer zu einem Gericht.
- **⇄ Körbe tauschen:** Die Einstellungen hängen an der Zutat, nicht an der Korbnummer. Tauschen legt die Pommes (200 °C, 16 Min.) in Korb 2 und das Hähnchen (190 °C, 40 Min.) in Korb 1 – **nur für diesen Start**; das gespeicherte Gericht bleibt unverändert. Dauerhaft änderst du es mit *Bearbeiten* oder *Duplizieren*.
- **Bearbeiten, duplizieren, löschen:** Vor dem Löschen kommt eine Sicherheitsabfrage (Karte) bzw. braucht es `confirm: true` (Aktion).
- Gerichte speichert Home Assistant dauerhaft (übersteht Neustarts); sie gelten für alle Fritteusen des Kontos.
- Entitäten: `select.…_gericht` (gewähltes Gericht), `button.…_gericht_starten` / `…_gericht_korb_1_starten` / `…_gericht_korb_2_starten`, `switch.…_korbe_tauschen_nachster_start` (geht nach dem Start wieder aus), `sensor.…_gespeicherte_gerichte` (alle Gerichte als Attribute).

```yaml
action: cosori_airfryer.save_dish
data:
  device_id: <deine Fritteuse>
  name: Pommes + Hähnchen
  sync: true
  basket_1: {food: Pommes, mode: airfry, temperature: 200, duration: 16, shake: true}
  basket_2: {food: Hähnchenbrustfilet (gefroren), mode: airfry, temperature: 190, duration: 40}
```

```yaml
action: cosori_airfryer.start_dish
data:
  device_id: <deine Fritteuse>
  dish_id: <ID aus save_dish oder dem Sensor>
  part: all          # oder chamber_1 / chamber_2
  swap: false        # true: Körbe nur für diesen Start tauschen
```

## Schüttel-Erinnerung

Eine eigene Funktion für einzelne Körbe, mit oder ohne Gericht: Schalte `switch.…_korb_1_schuttel_erinnerung` (bzw. Korb 2) ein und du bekommst bei **der Hälfte der Garzeit** dieses Korbs eine Push-Nachricht zum Schütteln oder Wenden. Bei Sync zählt die eigene Garzeit des Korbs, nicht die Wartezeit. Ein Gericht-Korb mit *Schütteln* schaltet die Erinnerung für diesen einen Garvorgang ein (die Nachricht nennt die Zutat). Sie nutzt das Benachrichtigungsziel aus den Optionen (ohne Ziel: eine Meldung in der Seitenleiste).

## Dienste

```yaml
action: cosori_airfryer.start_cooking
data:
  device_id: <Gerät>
  chamber: chamber_2      # chamber_1 | chamber_2 | whole | both
  mode: airfry            # airfry | roast | bake | grill | reheat | dry
  temperature: 190        # °C, wird auf die Programmgrenzen begrenzt
  duration: 15            # Minuten
```

```yaml
action: cosori_airfryer.end_cooking
data:
  device_id: <Gerät>
  chamber: both           # beendet alles
```

Beispiel-Benachrichtigung, wenn Korb 1 fertig ist:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.airfryer_korb_1_status
    to: cook_end
actions:
  - action: notify.notify
    data:
      message: Korb 1 ist fertig.
```

Beispiel: beide Körbe gleichzeitig mit denselben Einstellungen starten:

```yaml
action: cosori_airfryer.start_cooking
data:
  device_id: <Gerät>
  chamber: both
  mode: airfry
  temperature: 200
  duration: 20
```

Beispiel: Start so planen, dass das Essen um 18:30 fertig ist:

```yaml
action: cosori_airfryer.schedule_start
data:
  device_id: <Gerät>
  time: "2026-12-24 18:30:00"
  type: finish
```

## Fehlersuche

| Problem | Lösung |
|---|---|
| Anmeldung schlägt fehl | E-Mail/Passwort aus der VeSync-App verwenden, Ländercode prüfen (`DE`, `US` …). |
| Entitäten „nicht verfügbar“ | `binary_sensor.…_cloud_verbindung` prüfen – die Fritteuse muss in der VeSync-App online sein. |
| Werte hinken hinterher | Cloud-Polling: 15 s beim Garen, sonst 60 s. Das ist so gewollt. |
| Keine Push-Meldung | In den Optionen „Benachrichtigungen senden“ einschalten und einen `notify.mobile_app_…`-Dienst eintragen. |

## Lizenz

MIT – siehe [LICENSE](LICENSE). Kein offizielles Cosori- oder VeSync-Projekt.
