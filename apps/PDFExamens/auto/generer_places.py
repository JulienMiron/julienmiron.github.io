#!/usr/bin/env python3
"""
Génère les copies et les places d'un examen sans écran, avec la page PDFExamens elle-même.

Même répartition et mêmes PDF que si l'app était utilisée à la main : le script ouvre index.html
dans Chrome sans interface, y charge les fichiers, applique la configuration et clique sur « Générer ».
Utilisé par l'assistant des examens (tâche planifiée) ; utilisable aussi à la main.

Entrées (dossier --entrees) : la liste des étudiants Brio (.xlsx), le PDF de l'examen, et au besoin
accommodements.xlsx et la liste hors campus. Les fichiers sont reconnus par leur contenu, comme dans l'app.

Configuration (--config, JSON) :
{
  "cours": "STT-1900",
  "examen": "Examen 1",
  "deroulement": "Groupe : 88927\\nLe 18 févr. de 13 h 30 à 16 h 20\\nLieu : VCH-2850\\n...",  # texte au format Brio
  "enseignants": {"88927": "Julien Miron", "88928": "Thierry Duchesne"},   # optionnel : case cochée par NRC
  "capacites": {"VCH-9999": 40},          # optionnel : locaux absents du catalogue de l'app
  "copies_vierges_pct": 2,                # optionnel
  "numerotation_depart": 1,               # optionnel
  "numerotation_par_local": true          # optionnel
}

Sortie (--sortie) : examens_personnalises.zip, Recapitulatif_etudiants.xlsx et repartition.json.
Code de sortie 0 si tout va bien ; sinon le message d'erreur de l'app est affiché et le code est 1.

Dépendances : pip install playwright ; un Chrome/Chromium (--chrome). Les bibliothèques JavaScript de la
page sont prises sur le CDN ; si le CDN est inaccessible, elles sont installées une fois avec npm
(mêmes versions, même empreinte d'intégrité).
"""
import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE_SITE = ICI.parent.parent.parent          # dépôt julienmiron.github.io
PAGE = "apps/PDFExamens/index.html"
CACHE = Path.home() / ".cache" / "pdfexamens-libs"
LIBS = {  # nom du fichier sur le CDN -> (paquet npm@version, chemin dans le paquet)
    "pdf-lib.min.js": ("pdf-lib@1.17.1", "pdf-lib/dist/pdf-lib.min.js"),
    "jszip.min.js": ("jszip@3.10.1", "jszip/dist/jszip.min.js"),
    "xlsx.full.min.js": ("xlsx@0.18.5", "xlsx/dist/xlsx.full.min.js"),
    "pdf.min.js": ("pdfjs-dist@3.11.174", "pdfjs-dist/build/pdf.min.js"),
}


def libs_locales():
    chemins = {nom: CACHE / "node_modules" / rel for nom, (_, rel) in LIBS.items()}
    if not all(p.exists() for p in chemins.values()):
        CACHE.mkdir(parents=True, exist_ok=True)
        if not (CACHE / "package.json").exists():
            (CACHE / "package.json").write_text('{"name":"pdfexamens-libs","private":true}')
        subprocess.run(["npm", "install", "--silent", *[pkg for pkg, _ in LIBS.values()]], cwd=CACHE, check=True)
    return chemins


def serveur():
    class Silencieux(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    handler = partial(Silencieux, directory=str(RACINE_SITE))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


async def generer(a, config):
    from playwright.async_api import async_playwright
    entrees = sorted(p for p in Path(a.entrees).iterdir()
                     if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm", ".xls", ".csv", ".pdf")
                     and not p.name.startswith(("~$", ".")) and "solution" not in p.name.lower())
    if not entrees:
        raise RuntimeError(f"Aucun fichier dans {a.entrees}")
    httpd = serveur()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/{PAGE}"
    dialogues = []
    async with async_playwright() as p:
        lancement = {"args": ["--no-sandbox"]}
        if a.chrome:
            lancement["executable_path"] = a.chrome
        nav = await p.chromium.launch(**lancement)
        ctx = await nav.new_context(accept_downloads=True)
        if a.libs_locales:
            chemins = libs_locales()

            async def cdn(route):
                await route.fulfill(path=str(chemins[route.request.url.split("/")[-1]]),
                                    content_type="application/javascript", headers={"Access-Control-Allow-Origin": "*"})
            await ctx.route("https://cdn.jsdelivr.net/**", cdn)
        page = await ctx.new_page()
        erreurs = []
        page.on("pageerror", lambda e: erreurs.append(str(e)))

        async def dialogue(d):
            dialogues.append(d.message)
            await d.accept()
        page.on("dialog", lambda d: asyncio.ensure_future(dialogue(d)))
        await page.goto(url)
        await page.wait_for_function("typeof XLSX !== 'undefined' && typeof JSZip !== 'undefined' && typeof PDFLib !== 'undefined'", timeout=60000)

        # Fichiers, un à un (comme « ajouter un fichier » dans l'app)
        for f in entrees:
            await page.set_input_files("#singleFileInput", str(f))
            await page.wait_for_timeout(1200)
        ok = await page.evaluate("Boolean(folderBrioFile) && Boolean(folderPdfFile)")
        if not ok:
            raise RuntimeError("Liste des étudiants ou PDF de l'examen non reconnu parmi : " + ", ".join(f.name for f in entrees))

        # Nom de l'évaluation, sigle, options
        await page.fill("#evalName", config["examen"])
        await page.fill("#courseName", config["cours"])
        if "copies_vierges_pct" in config:
            await page.fill("#blankPercent", str(config["copies_vierges_pct"]))
        if "numerotation_depart" in config:
            await page.fill("#numberingStart", str(config["numerotation_depart"]))
        if "numerotation_par_local" in config:
            await page.set_checked("#numberingResetPerRoom", bool(config["numerotation_par_local"]))

        # Locaux et heures (texte au format du déroulement Brio)
        await page.fill("#brioScheduleText", config["deroulement"])
        await page.dispatch_event("#brioScheduleText", "input")
        await page.wait_for_timeout(500)
        manque = await page.evaluate("""(caps) => {
            for (const [n, c] of Object.entries(caps || {})) { const r = addRegularRoom(n, c); if (r) r.capacity = c; }
            renderRoomsUI();
            return regularRooms.filter(r => !(r.capacity > 0)).map(r => r.name);
        }""", config.get("capacites", {}))
        if manque:
            raise RuntimeError(f"Capacité inconnue pour : {', '.join(manque)} (ajouter « capacites » dans la configuration)")

        # Case de l'enseignant par NRC
        if config.get("enseignants"):
            probleme = await page.evaluate("""(map) => {
                const noms = teacherBoxes.map(b => b.name);
                if (noms.length === 0) return '';
                const absents = [];
                for (const section of brioSections) {
                    const nrc = sectionNumber(section);
                    const nom = map[nrc];
                    if (nom === undefined) continue;
                    if (nom && !noms.includes(nom)) { absents.push(`${nrc} : ${nom} (cases : ${noms.join(', ')})`); continue; }
                    sectionTeacherMap.set(section, nom || '');
                }
                renderVerification();
                return absents.join(' ; ');
            }""", config["enseignants"])
            if probleme:
                raise RuntimeError("Enseignant introuvable dans les cases du PDF : " + probleme)

        repartition = await page.evaluate("JSON.stringify(computeRoomPlan())")
        verification = await page.inner_text("#verificationList")

        try:
            async with page.expect_download(timeout=a.delai * 1000) as dl:
                await page.click("#generateBtn")
            telechargement = await dl.value
        except Exception:
            msg = " | ".join(dialogues) or "aucun téléchargement"
            raise RuntimeError(f"La génération a échoué : {msg}")
        sortie = Path(a.sortie)
        sortie.mkdir(parents=True, exist_ok=True)
        zip_path = sortie / "examens_personnalises.zip"
        await telechargement.save_as(str(zip_path))
        await nav.close()
    httpd.shutdown()
    if erreurs:
        print("Erreurs JavaScript :", erreurs, file=sys.stderr)
    with zipfile.ZipFile(zip_path) as z:
        with z.open("listes_presence/Recapitulatif_etudiants.xlsx") as src, open(sortie / "Recapitulatif_etudiants.xlsx", "wb") as dst:
            shutil.copyfileobj(src, dst)
        n_pdf = sum(1 for n in z.namelist() if n.endswith(".pdf") and not n.startswith("listes_presence/"))
    plan = json.loads(repartition)
    resultat = {"zip": str(zip_path), "pdf_copies": n_pdf, "repartition": plan,
                "verification": verification, "messages": dialogues}
    (sortie / "repartition.json").write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultat


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entrees", required=True, help="dossier des fichiers de l'examen")
    ap.add_argument("--config", required=True, help="fichier JSON de configuration")
    ap.add_argument("--sortie", required=True, help="dossier où écrire le ZIP et le récapitulatif")
    ap.add_argument("--chrome", help="chemin de Chrome/Chromium (défaut : celui de Playwright)")
    ap.add_argument("--libs-locales", action="store_true", help="servir les bibliothèques JS depuis npm plutôt que le CDN")
    ap.add_argument("--delai", type=int, default=600, help="secondes maximum pour la génération (défaut 600)")
    a = ap.parse_args()
    config = json.loads(Path(a.config).read_text(encoding="utf-8"))
    for requis in ("cours", "examen", "deroulement"):
        if not config.get(requis):
            sys.exit(f"Configuration : « {requis} » manquant.")
    try:
        r = asyncio.run(generer(a, config))
    except Exception as ex:
        sys.exit(f"ÉCHEC : {ex}")
    print(json.dumps({k: v for k, v in r.items() if k != "verification"}, ensure_ascii=False, indent=2))
    print(r["verification"])


if __name__ == "__main__":
    main()
