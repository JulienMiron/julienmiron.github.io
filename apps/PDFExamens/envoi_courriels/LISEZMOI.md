# Envoi des courriels d'examen

0. Au lancement, une fenêtre s'ouvre pour choisir `Recapitulatif_etudiants.xlsx` (elle s'ouvre dans le dernier dossier utilisé ; `--recap fichier.xlsx` la remplace). Ce dossier est dans le dépôt SitePerso : `.gitignore` empêche de publier `envois_log.csv` (NI, courriels).
1. Ouvre OneDrive (le récapitulatif doit être téléchargé sur le Mac, pas « en ligne seulement »).
2. Relis `gabarit.txt` (texte, date, signature). Champs : {prenom_nom} {ni} {local} {place} {section} {cours} {examen} {heure_debut} {heure_fin} {bloc_acc}.
3. Dans Terminal, depuis ce dossier :

```
python3 envoi_courriels.py                                   # essai à blanc : affiche un exemple, n'envoie rien
python3 envoi_courriels.py --brouillons --vers julien.miron@mat.ulaval.ca --limite 3   # 3 brouillons Outlook adressés à toi
python3 envoi_courriels.py --envoyer --vers julien.miron@mat.ulaval.ca --limite 3      # 3 vrais envois de test, à toi
python3 envoi_courriels.py --envoyer                         # envoi réel
```

- `envois_log.csv` garde la trace : relancer la commande ne renvoie pas aux étudiants déjà traités.
- Un étudiant sans courriel valide est signalé et sauté. Aucune pièce jointe n'est envoyée.
- `--ni 12345678` cible un étudiant ; `--backend mail` utilise Apple Mail .

## Test complet (9 étudiants fictifs, adresses à toi)
```
python3 envoi_courriels.py --recap Recapitulatif_etudiants_TEST.xlsx --log test_log.csv
python3 envoi_courriels.py --recap Recapitulatif_etudiants_TEST.xlsx --log test_log.csv --envoyer
```
(3 réguliers, 3 accommodements, 3 hors campus ; `--limite 1` pour n'en envoyer qu'un.)

# Surveillants et correcteurs : `envoi_equipe.py`

Remplir les étapes 4 (Surveillance) et 5 (Correction) de l'app, puis générer le ZIP (ou cliquer sur « Télécharger seulement les fichiers de l'équipe »). Extraire le dossier `equipe/` : `Plan_surveillance.xlsx`, `Resume_locaux.txt`, `Correcteurs.xlsx` et, si choisi, `Solutions.pdf`.

Relire `gabarit_equipe.txt` (sections [SURVEILLANTS], [RESUME_LOCAUX], [CORRECTEURS], [HEURES]). Puis, depuis ce dossier :

```
python3 envoi_equipe.py surveillants                 # essai à blanc : affiche le courriel des rendez-vous
python3 envoi_equipe.py surveillants --brouillons    # l'ouvre dans Outlook (À : surveillants, Cc : collègue)
python3 envoi_equipe.py resume --brouillons          # répartition des locaux à MAT Examens, collègue en copie
python3 envoi_equipe.py correcteurs --brouillons     # questions de chacun, Solutions.pdf en pièce jointe
python3 envoi_equipe.py heures --brouillons          # après la correction : heures pour la paie (Catherine Lévesque)
```

- Une fenêtre demande le dossier `equipe/` (ou le dossier du ZIP extrait) ; `--dossier chemin` la remplace.
- `--vers moi@ulaval.ca` envoie le brouillon à toi seulement, sans copie ; `--envoyer` envoie sans passer par le brouillon.
- Les enseignants ne reçoivent pas le courriel de rendez-vous ; un surveillant sans courriel (ex. « CADRE #1 ») est listé mais n'est pas destinataire.
- Pour `heures` : remplir la colonne « Heures » de la feuille « Heures » de `Correcteurs.xlsx` (virgule ou point acceptés). `--paie autre@ulaval.ca` change le destinataire.
- Les collègues en copie viennent du champ « Collègue(s) du cours » de l'étape 4 (feuille « Infos »).
