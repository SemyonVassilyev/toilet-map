# toilet-map 🚽

> Working title. A better name is coming, we promise.

**How safe is your city — bladder-wise?**

Every toilet map shows you dots. This project shows you **danger zones**: the map
of Paris painted green, yellow and red by *walking time* to the nearest public
toilet, computed over the real pedestrian street network — not as-the-crow-flies.

Pick your situation:

| Mode | You can hold it for… |
|------|----------------------|
| 😌 Fine | ~10 minutes |
| ☕ Two coffees in | ~5 minutes |
| 🍺 Oktoberfest | ~2 minutes |

Switching modes instantly repaints the city.

## Live

🗺️ **[semyonvassilyev.github.io/toilet-map](https://semyonvassilyev.github.io/toilet-map/)**
— pick your mode and zoom around. Try [Oktoberfest](https://semyonvassilyev.github.io/toilet-map/#mode=beer)
if you enjoy the color red.

## How it works

An offline Python pipeline pulls public toilets and the pedestrian graph from
[OpenStreetMap](https://www.openstreetmap.org/), runs a multi-source shortest
path from all toilets at once, and exports a walking-time field as GeoJSON. A
static web page renders it with MapLibre and applies mode thresholds
client-side. No backend, no accounts, no tracking, no API keys.

See [docs/architecture.md](docs/architecture.md) (in Russian) for details and
[docs/decisions/](docs/decisions/) for why things are the way they are.

## Running the pipeline

Coming with the first pipeline release.

## Data & disclaimers

Toilet locations and street network © OpenStreetMap contributors, available
under the [ODbL](https://www.openstreetmap.org/copyright). A red zone can mean
"no toilet" *or* "nobody mapped the toilet yet" — this is a joke project with
honest GIS underneath, not a medical device. When in doubt, walk faster.

## License

Code: [MIT](LICENSE). Data: ODbL (OpenStreetMap).
