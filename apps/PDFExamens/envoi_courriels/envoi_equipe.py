#!/usr/bin/env python3
"""
Brouillons Outlook pour l'équipe d'un examen : surveillants, collègues et MAT Examens, correcteurs, paie.

Lit le dossier  equipe/  du ZIP produit par l'app PDFExamens (étapes 4 et 5) :
    Plan_surveillance.xlsx, Correcteurs.xlsx, et au besoin Solutions.pdf
et ouvre dans Outlook un brouillon par commande (rien n'est envoyé sans --envoyer).

Aucune dépendance à installer : Python 3 standard (macOS) seulement.

Commandes (voir LISEZMOI.md) :
    python3 envoi_equipe.py surveillants     # rendez-vous aux surveillants (un courriel groupé, collègue en copie)
    python3 envoi_equipe.py resume           # répartition des locaux et des surveillants à MAT Examens et au collègue
    python3 envoi_equipe.py correcteurs      # questions de chacun + solutions en pièce jointe, collègue en copie
    python3 envoi_equipe.py heures           # heures de correction (feuille « Heures » remplie) pour la paie

Sans --brouillons ni --envoyer : essai à blanc, le courriel est affiché dans le Terminal.
"""
import argparse
import re
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from envoi_courriels import NS, _col_index, heure_hhmm

ICI = Path(__file__).resolve().parent
EXAMENS = "examens@mat.ulaval.ca"
PAIE = "Catherine.Levesque@mat.ulaval.ca"
DERNIER = ICI / ".dernier_dossier_equipe"
COURRIEL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ----------------------------------------------------------------------------- lecture xlsx (par nom de feuille)
def lire_feuilles(chemin):
    """Retourne {nom de feuille: [lignes]} ; chaque ligne est une liste de chaînes."""
    rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(chemin) as z:
        partages = []
        if "xl/sharedStrings.xml" in z.namelist():
            racine = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in racine.findall("m:si", NS):
                partages.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
        classeur = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        cibles = {r.get("Id"): r.get("Target") for r in rels}
        feuilles = {}
        for f in classeur.iter("{%s}sheet" % NS["m"]):
            cible = cibles[f.get(rel_ns)].lstrip("/")
            cible = cible if cible.startswith("xl/") else "xl/" + cible
            feuille = ET.fromstring(z.read(cible))
            lignes = []
            for row in feuille.iter("{%s}row" % NS["m"]):
                valeurs = {}
                for c in row.findall("m:c", NS):
                    t, v = c.get("t"), c.find("m:v", NS)
                    if t == "inlineStr":
                        txt = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
                    elif v is None or v.text is None:
                        txt = ""
                    elif t == "s":
                        txt = partages[int(v.text)]
                    else:
                        txt = v.text
                    valeurs[_col_index(c.get("r"))] = txt
                if valeurs:
                    lignes.append([valeurs.get(i, "") for i in range(max(valeurs) + 1)])
            feuilles[f.get("name")] = lignes
    return feuilles


def en_dicts(lignes):
    if not lignes:
        return []
    entete = [h.strip() for h in lignes[0]]
    out = []
    for l in lignes[1:]:
        l = l + [""] * (len(entete) - len(l))
        d = {h: (l[i] or "").strip() for i, h in enumerate(entete)}
        if any(d.values()):
            out.append(d)
    return out


def infos(feuilles):
    return {d.get("Champ", ""): d.get("Valeur", "") for d in en_dicts(feuilles.get("Infos", []))}


def heure_jolie(v):
    """« 13h15 » / « 13:15 » / 0.55 -> « 13 h 15 » ; « 13h00 » -> « 13 h »."""
    h = heure_hhmm(v)
    m = re.match(r"^(\d{2})h(\d{2})$", h)
    if not m:
        return h
    hh, mm = int(m.group(1)), m.group(2)
    return f"{hh} h" if mm == "00" else f"{hh} h {mm}"


def adresses(texte):
    return [a for a in re.split(r"[,;\s]+", texte or "") if COURRIEL_RE.match(a)]


# ----------------------------------------------------------------------------- gabarit
def charger_gabarit(chemin):
    sections, courante = {}, None
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\[([A-Z_]+)\]\s*$", ligne)
        if m:
            courante = m.group(1)
            sections[courante] = []
        elif courante:
            sections[courante].append(ligne)
    out = {}
    for nom, lignes in sections.items():
        texte = "\n".join(lignes).strip("\n")
        m = re.match(r"^Sujet:\s*(.*)\n+", texte + "\n")
        if not m:
            sys.exit(f"La section [{nom}] de {chemin.name} doit commencer par une ligne « Sujet: ... »")
        out[nom] = (m.group(1).strip(), texte[m.end():].strip("\n"))
    return out


class _Defaut(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def remplir(gabarit, section, champs):
    if section not in gabarit:
        sys.exit(f"Section [{section}] absente du gabarit.")
    sujet, corps = gabarit[section]
    champs = _Defaut(champs)
    corps = re.sub(r"\n{3,}", "\n\n", corps.format_map(champs)).strip() + "\n"
    corps = re.sub(r"(?<!\.)\.\.(?!\.)", ".", corps)   # « le 13 déc.. » -> « le 13 déc. »
    return sujet.format_map(champs), corps


# ----------------------------------------------------------------------------- courriels
def composer_surveillants(plan, gabarit):
    inf = infos(plan)
    survs = en_dicts(plan.get("Surveillants", []))
    lignes, dest, sans_courriel = [], [], []
    for s in survs:
        if not s.get("Local"):
            continue
        if s.get("Rôle") == "Enseignant":
            continue
        heure = heure_jolie(s.get("Arrivée", ""))
        lignes.append(f"{s['Nom']} : {s['Local']}" + (f" à {heure}" if heure else ""))
        if COURRIEL_RE.match(s.get("Courriel", "")):
            if s["Courriel"] not in dest:
                dest.append(s["Courriel"])
        else:
            sans_courriel.append(s["Nom"])
    if not lignes:
        sys.exit("Aucun surveillant placé dans un local : remplissez l'étape 4 de l'app.")
    sujet, corps = remplir(gabarit, "SURVEILLANTS", {
        "cours": inf.get("Cours", ""), "examen": inf.get("Examen", ""), "date": inf.get("Date", ""),
        "rendez_vous": "\n".join(lignes)})
    avert = [f"Sans courriel (non destinataire) : {', '.join(sans_courriel)}"] if sans_courriel else []
    return [(dest, adresses(inf.get("Copie", "")), sujet, corps, [], avert)]


def composer_resume(plan, gabarit, dossier):
    inf = infos(plan)
    fichier = dossier / "Resume_locaux.txt"
    if fichier.exists():
        resume = fichier.read_text(encoding="utf-8").strip()
        # la 1re ligne (titre) est déjà dans le sujet
        resume = resume.split("\n", 1)[1].strip() if "\n" in resume else resume
    else:
        lignes = []
        for r in en_dicts(plan.get("Locaux", [])):
            lignes.append(f"{r['Local']} ({r['Type'].lower()}) — {r['Effectif']} étudiants, "
                          f"{heure_jolie(r['Début'])} à {heure_jolie(r['Fin'])}\n"
                          f"   Noms : de {r['Noms de']} à {r['Noms à']}\n"
                          f"   Surveillance : {r['Surveillants'] or 'à confirmer'}")
        resume = "\n\n".join(lignes)
    sujet, corps = remplir(gabarit, "RESUME_LOCAUX", {
        "cours": inf.get("Cours", ""), "examen": inf.get("Examen", ""), "date": inf.get("Date", ""), "resume": resume})
    return [([EXAMENS], adresses(inf.get("Copie", "")), sujet, corps, [], [])]


def composer_correcteurs(corr, gabarit, dossier):
    inf = infos(corr)
    att = en_dicts(corr.get("Attribution", []))
    if not att:
        sys.exit("Aucun correcteur dans Correcteurs.xlsx.")
    solutions = dossier / "Solutions.pdf"
    pj = [solutions] if solutions.exists() else []
    lignes = [f"{a['Nom']} : {a['Questions'] or '(à préciser)'}" for a in att]
    sujet, corps = remplir(gabarit, "CORRECTEURS", {
        "cours": inf.get("Cours", ""), "examen": inf.get("Examen", ""), "date": inf.get("Date", ""),
        "copies": inf.get("Copies avant retour", "30") or "30",
        "phrase_solutions": "Vous trouverez en pièce jointe les solutions de l'examen. " if pj else "",
        "attribution": "\n".join(lignes)})
    dest = [a["Courriel"] for a in att if COURRIEL_RE.match(a.get("Courriel", ""))]
    avert = [f"Sans questions : {', '.join(a['Nom'] for a in att if not a['Questions'])}"] if any(not a["Questions"] for a in att) else []
    if not pj:
        avert.append("Aucun Solutions.pdf dans le dossier : le courriel part sans pièce jointe.")
    return [(dest, adresses(inf.get("Copie", "")), sujet, corps, pj, avert)]


def composer_heures(corr, gabarit, destinataire):
    inf = infos(corr)
    heures = en_dicts(corr.get("Heures", []))
    lignes, total, manquants = [], 0.0, []
    for h in heures:
        brut = (h.get("Heures") or "").replace(",", ".").strip()
        try:
            n = float(brut)
        except ValueError:
            manquants.append(h["Nom"])
            continue
        total += n
        txt = f"{n:g}".replace(".", ",")
        lignes.append(f"{h['Nom']} ({h['Courriel']}) : {txt} h" + (f" — {h['Remarques']}" if h.get("Remarques") else ""))
    if manquants:
        sys.exit("Heures manquantes dans la feuille « Heures » de Correcteurs.xlsx pour : " + ", ".join(manquants))
    sujet, corps = remplir(gabarit, "HEURES", {
        "cours": inf.get("Cours", ""), "examen": inf.get("Examen", ""),
        "heures": "\n".join(lignes), "total": f"{total:g}".replace(".", ",")})
    return [([destinataire], [], sujet, corps, [], [])]


# ----------------------------------------------------------------------------- Outlook / Mail (AppleScript)
APPLESCRIPT = {
    "outlook": '''
on run argv
    set {sujet, corps, aListe, ccListe, pjListe, mode} to {item 1 of argv, item 2 of argv, item 3 of argv, item 4 of argv, item 5 of argv, item 6 of argv}
    tell application "Microsoft Outlook"
        set m to make new outgoing message with properties {subject:sujet, plain text content:corps}
        repeat with a in paragraphs of aListe
            if (a as text) is not "" then make new to recipient at m with properties {email address:{address:(a as text)}}
        end repeat
        repeat with a in paragraphs of ccListe
            if (a as text) is not "" then make new cc recipient at m with properties {email address:{address:(a as text)}}
        end repeat
        repeat with p in paragraphs of pjListe
            if (p as text) is not "" then make new attachment at m with properties {file:(POSIX file (p as text))}
        end repeat
        if mode is "envoyer" then
            send m
        else
            open m
        end if
    end tell
end run
''',
    "mail": '''
on run argv
    set {sujet, corps, aListe, ccListe, pjListe, mode} to {item 1 of argv, item 2 of argv, item 3 of argv, item 4 of argv, item 5 of argv, item 6 of argv}
    tell application "Mail"
        set m to make new outgoing message with properties {subject:sujet, content:corps & return & return, visible:(mode is not "envoyer")}
        tell m
            repeat with a in paragraphs of aListe
                if (a as text) is not "" then make new to recipient at end of to recipients with properties {address:(a as text)}
            end repeat
            repeat with a in paragraphs of ccListe
                if (a as text) is not "" then make new cc recipient at end of cc recipients with properties {address:(a as text)}
            end repeat
            repeat with p in paragraphs of pjListe
                if (p as text) is not "" then make new attachment with properties {file name:(POSIX file (p as text))} at after the last paragraph
            end repeat
        end tell
        if mode is "envoyer" then send m
    end tell
end run
''',
}


def ouvrir(backend, mode, dest, cc, sujet, corps, pj):
    r = subprocess.run(
        ["osascript", "-e", APPLESCRIPT[backend], sujet, corps, "\n".join(dest), "\n".join(cc),
         "\n".join(str(p) for p in pj), mode],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript a échoué")


# ----------------------------------------------------------------------------- choix du dossier
def choisir_dossier():
    """Fenêtre macOS « Choisir un dossier » : le dossier equipe/ extrait du ZIP."""
    debut = ""
    if DERNIER.exists():
        d = DERNIER.read_text(encoding="utf-8").strip()
        if Path(d).is_dir():
            debut = f' default location (POSIX file "{d}" as alias)'
    script = f'POSIX path of (choose folder with prompt "Choisir le dossier equipe (extrait du ZIP)"{debut})'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("Aucun dossier choisi." if "-128" in r.stderr else f"Sélecteur impossible : {r.stderr.strip()}")
    chemin = Path(r.stdout.strip())
    DERNIER.write_text(str(chemin.parent), encoding="utf-8")
    return chemin


def trouver_dossier(chemin):
    """Accepte le dossier equipe/, le dossier du ZIP extrait qui le contient, ou un des fichiers."""
    chemin = chemin.expanduser().resolve()
    if chemin.is_file():
        chemin = chemin.parent
    if (chemin / "equipe").is_dir():
        chemin = chemin / "equipe"
    return chemin


# ----------------------------------------------------------------------------- principal
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commande", choices=["surveillants", "resume", "correcteurs", "heures"])
    ap.add_argument("--dossier", type=Path, help="dossier equipe/ extrait du ZIP (défaut : une fenêtre te laisse le choisir)")
    ap.add_argument("--gabarit", type=Path, default=ICI / "gabarit_equipe.txt")
    ap.add_argument("--backend", choices=["outlook", "mail"], default="outlook")
    ap.add_argument("--brouillons", action="store_true", help="ouvre le courriel dans Outlook sans l'envoyer")
    ap.add_argument("--envoyer", action="store_true", help="envoie réellement (sinon : essai à blanc)")
    ap.add_argument("--vers", help="adresse de test : le courriel va seulement à cette adresse, sans copie")
    ap.add_argument("--paie", default=PAIE, help=f"destinataire des heures de correction (défaut {PAIE})")
    a = ap.parse_args()

    dossier = trouver_dossier(a.dossier) if a.dossier else trouver_dossier(choisir_dossier())
    gabarit = charger_gabarit(a.gabarit)
    besoin = "Plan_surveillance.xlsx" if a.commande in ("surveillants", "resume") else "Correcteurs.xlsx"
    fichier = dossier / besoin
    if not fichier.exists():
        sys.exit(f"{besoin} introuvable dans {dossier}.\n"
                 f"Remplis l'étape {'4' if besoin.startswith('Plan') else '5'} de l'app, puis extrais le dossier equipe/ du ZIP.")
    try:
        feuilles = lire_feuilles(fichier)
    except (OSError, KeyError, zipfile.BadZipFile) as ex:
        sys.exit(f"Impossible de lire {fichier.name} ({ex}). S'il est dans OneDrive, garde-le sur cet appareil.")

    if a.commande == "surveillants":
        courriels = composer_surveillants(feuilles, gabarit)
    elif a.commande == "resume":
        courriels = composer_resume(feuilles, gabarit, dossier)
    elif a.commande == "correcteurs":
        courriels = composer_correcteurs(feuilles, gabarit, dossier)
    else:
        courriels = composer_heures(feuilles, gabarit, a.paie)

    mode = "envoyer" if a.envoyer else "brouillon"
    for dest, cc, sujet, corps, pj, avert in courriels:
        if a.vers:
            dest, cc = [a.vers], []
        if not dest:
            sys.exit("Aucun destinataire avec une adresse valide.")
        print("=" * 70)
        print(f"À : {', '.join(dest)}")
        if cc:
            print(f"Cc : {', '.join(cc)}")
        if pj:
            print(f"Pièce jointe : {', '.join(p.name for p in pj)}")
        print(f"Sujet : {sujet}\n\n{corps}" + "=" * 70)
        for w in avert:
            print(f"⚠️  {w}")
        if not (a.brouillons or a.envoyer):
            print("Essai à blanc : rien n'a été ouvert ni envoyé. Ajoute --brouillons pour ouvrir le brouillon dans Outlook.")
            continue
        try:
            ouvrir(a.backend, mode, dest, cc, sujet, corps, pj)
            print("Envoyé." if a.envoyer else "Brouillon ouvert dans Outlook : relis-le, puis envoie-le.")
        except Exception as ex:
            sys.exit(f"Erreur : {ex}")


if __name__ == "__main__":
    main()
