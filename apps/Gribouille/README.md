# Gribouille-moi ça!

Jeu de dessin et de bluff en français, de 3 à 10 joueurs, chacun sur son téléphone.

## Configuration de Firebase (une seule fois, environ 10 minutes)

1. Sur https://console.firebase.google.com, crée un projet (Google Analytics n'est pas nécessaire).
2. **Authentication** > Commencer > Méthode de connexion : active **Anonyme**.
3. **Authentication** > Paramètres > Domaines autorisés : ajoute `julienmiron.ca` (et `julienmiron.github.io`).
4. **Firestore Database** > Créer une base de données (mode production, région `northamerica-northeast1` à Montréal).
5. **Firestore** > Règles : remplace le contenu par celui du fichier `firestore.rules`, puis Publier.
6. **Paramètres du projet** (roue dentée) > Vos applications > icône Web `</>` : enregistre une application, puis copie l'objet `firebaseConfig` dans `config.js`.

La clé `apiKey` de Firebase n'est pas un secret : elle peut être publiée sur GitHub. Ce sont les règles Firestore qui protègent les données.

## Mise en ligne

Le dossier est publié avec le site Quarto (voir `resources` dans `_quarto.yml`). Le jeu est à https://julienmiron.ca/apps/Gribouille/

## Fichiers

- `index.html` : le jeu
- `config.js` : ta configuration Firebase
- `firestore.rules` : règles de sécurité de la base de données
