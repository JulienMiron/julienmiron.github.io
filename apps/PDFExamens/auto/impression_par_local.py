#!/usr/bin/env python3
"""
Regroupe les copies du ZIP de PDFExamens en PDF d'impression, un par local, dans l'ordre des places,
découpés en parties d'au plus --max-mo Mo (le connecteur OneDrive refuse les fichiers trop gros).

    python3 impression_par_local.py examens_personnalises.zip --sortie dossier/ [--max-mo 7]

Produit Impression_<LOCAL>_partie<N>.pdf (ou Impression_<LOCAL>.pdf s'il n'y a qu'une partie),
Impression_copies_vierges.pdf, et affiche la liste des fichiers créés. Dépendance : pip install pypdf
"""
import argparse
import io
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

from pypdf import PdfReader, PdfWriter


def taille(writer):
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zip", type=Path)
    ap.add_argument("--sortie", type=Path, required=True)
    ap.add_argument("--max-mo", type=float, default=7.0)
    a = ap.parse_args()
    limite = int(a.max_mo * 1024 * 1024)
    a.sortie.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(a.zip) as z:
        noms = [n for n in z.namelist() if n.lower().endswith(".pdf") and not n.startswith("listes_presence/")]
        # Nom des copies : <indice du local><place>_<LOCAL>_<Nom>_<Prénom>.pdf ; l'ordre alphabétique des noms
        # de fichiers suit donc les places. Les copies vierges : 4000_copie_vierge_NNN.pdf
        groupes = defaultdict(list)
        for n in sorted(noms):
            base = Path(n).name
            if base.startswith("4000_copie_vierge"):
                groupes["copies_vierges"].append(n)
                continue
            m = re.match(r"^\d+_([A-Z]{2,4}-\d{3,5}[A-Z]?)_", base)
            groupes[m.group(1) if m else "sans_local"].append(n)
        crees = []
        for etiquette, fichiers in groupes.items():
            # Découpage d'après la taille des copies sources (estimation prudente : 90 % de la limite)
            parties, courant, octets = [], [], 0
            for f in fichiers:
                t = z.getinfo(f).file_size
                if courant and octets + t > 0.9 * limite:
                    parties.append(courant)
                    courant, octets = [], 0
                courant.append(f)
                octets += t
            if courant:
                parties.append(courant)
            # Écrire chaque lot ; s'il dépasse quand même la limite, le couper en deux
            def ecrire(lot):
                w = PdfWriter()
                for f in lot:
                    for page in PdfReader(io.BytesIO(z.read(f))).pages:
                        w.add_page(page)
                octets = taille(w)
                if len(octets) > limite and len(lot) > 1:
                    return ecrire(lot[: len(lot) // 2]) + ecrire(lot[len(lot) // 2:])
                return [octets]
            morceaux = [m for lot in parties for m in ecrire(lot)]
            for i, octets in enumerate(morceaux, 1):
                nom = f"Impression_{etiquette}" + (f"_partie{i}" if len(morceaux) > 1 else "") + ".pdf"
                (a.sortie / nom).write_bytes(octets)
                crees.append(nom)
    for c in crees:
        print(c, (a.sortie / c).stat().st_size)
    if not crees:
        sys.exit("Aucune copie trouvée dans le ZIP.")


if __name__ == "__main__":
    main()
