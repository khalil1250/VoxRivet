# AssetGen · TRELLIS.2

[Comparer les modèles](../benchmark/index.html) · [Lire les résultats](../benchmark/rapport.md) · [Ouvrir les mesures](../benchmark/metrics.csv)

## Générer un GLB

Depuis le dossier `AssetGen` sous Windows, utiliser le Python de ComfyUI Desktop. L’installation testée contient déjà les modèles locaux de TRELLIS.2, DINOv3 et BiRefNet. Les chemins alternatifs sont décrits dans [comfy_driver.py](comfy_driver.py).

```powershell
$comfy = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
$python = "$comfy\.venv\Scripts\python.exe"
& $python -I -B -X utf8 assetgen.py model --help
& $python -I -B -X utf8 assetgen.py model --jobs "lapin=..\benchmark\bunny\reference.png" --out ..\MesAssets --seed 643911 --resume
```

**Solid 512 est le réglage par défaut** pour la commande `model` et le catalogue des objets. Dans **3D settings → Preset**, choisir `solid-512`, `solid-384` ou `udf`. Ces trois choix modifient uniquement le mode et la résolution du remeshing.

| Résultat | Options à ajouter à la commande |
|---|---|
| Solid 512 | Aucune, ou `--preset solid-512` |
| Solid 384 | `--preset solid-384` |
| UDF 512 | `--preset udf` |
| UDF 384 | `--mode udf --remesh 384` |

La commande sans preset conserve la forme TRELLIS à 1 536, la cible de 60 000 triangles, la texture 4 096, la normale 2 048, l’AO 1 024, la marge UV de 1 et le diagnostic désactivé. Les autres paramètres du catalogue sont inchangés. Pour retrouver l’ancien réglage UDF 768, utiliser `--mode udf --remesh 768`.

Pour reproduire les réglages de l’essai D (Solid 512) sur la même image, remplacer les arguments après `--seed 643911` par `--preset game-ready --mode solid --remesh 512 --padding 1 --validate`. Une nouvelle inférence GPU peut produire de légères variations. Le benchmark réutilise donc les tenseurs décodés.

Les commandes `concepts`, `preview`, `info` et `fit` restent disponibles. La forme `nom=image@32000` fixe le budget d’un seul job. Chaque modèle a son répertoire, son GLB et son fichier `*_summary.json`. Les noms connus de [subjects.json](subjects.json) ont aussi un GLB ajusté à l’échelle réelle. Les variantes suivantes sont isolées dans des sous-répertoires. Avec `--resume`, la signature des paramètres, de l’image et l’empreinte du GLB sont vérifiées avant réutilisation.

## Interface et configuration

Dans `ReviewLevelObjects.cmd`, ouvrir **3D settings** pendant la revue. Les champs laissés vides héritent des paramètres du catalogue ou du preset. **Apply for this run** applique les valeurs au lot en cours. Les décisions d’approbation des images sont conservées. Pour des références déjà approuvées, utiliser par exemple `ReviewLevelObjects.cmd models --preset game-ready --mode solid --validate`. Le catalogue reste la source des tailles et des prompts. `generate_production.py` produit uniquement les concepts 2D et n’applique aucun remeshing.

Les deux CLI acceptent `--config chemin.json` pour remplacer [remesh.json](remesh.json). Les objets de `level_objects.json` admettent ces réglages dans leur bloc `trellis2`. Dans `subjects.json`, utiliser le dictionnaire `trellis2` indexé par nom. Exemple de surcharge par objet à ajouter aux paramètres existants.

```json
{
  "category": "animal",
  "mode": "auto",
  "remesh": 384,
  "fill": 20.0,
  "qef": false,
  "smooth_iters": 20,
  "project_back": 0.0,
  "drop_small_components": 0.01,
  "faces": 28000,
  "texture": 2048,
  "padding": 4,
  "normal": 1024,
  "ao": 512,
  "preserve": false,
  "validate": true
}
```

La priorité va aux options explicites de la CLI ou de la fenêtre, puis au preset demandé en ligne de commande, aux champs de l’objet, au preset de l’objet et enfin aux valeurs par défaut. Le bloc `remesh_categories` associe des identifiants du catalogue à une catégorie lorsqu’elle est absente de l’objet. Les modèles non classés gardent UDF en AUTO. `--mode udf` et `--mode solid` permettent de choisir manuellement. QEF est désactivé par défaut.

**AUTO doit être choisi explicitement**, ou par un preset qui l’indique. Les catégories `human` et `animal` utilisent Solid 384, `monster` utilise Solid 512. Une résolution imposée par le catalogue, le preset ou l’utilisateur est prioritaire. Les autres catégories et les valeurs inconnues conservent UDF. `moving` active la séparation des pièces. La liste `validated_solid` interdit une règle AUTO Solid pour une catégorie non validée. N’y ajouter de catégorie qu’après comparaison des formes, des textures et des ouvertures sur des cas représentatifs.

| Preset | Forme / grille | Triangles visés | Base / normale / AO | Marge | Usage |
|---|---|---:|---|---:|---|
| `preview` | 1024 / 256 | 12 000 | 1024 / 512 / 512 | 3 | Itération rapide |
| `game-ready` | 1024 / 384 | 28 000 | 2048 / 1024 / 512 | 4 | Point de départ sur 16 Go |
| `high-quality` | 1280 / 512 | 60 000 | 4096 / 2048 / 1024 | 8 | Inspection rapprochée |
| `animation-ready` | 1024 / 384 | 28 000 | 2048 / 1024 / 512 | 4 | AUTO et diagnostic avant rigging |
| `custom` | Héritée | Hérité | Héritées | Héritée | Garder les réglages existants |

Les quatre presets numériques activent la validation. Le mode reste celui de l’objet sauf pour `animation-ready` ou en cas de choix manuel. Sur une carte de 16 Go, éviter une autre inférence simultanée. Réduire d’abord `--upsample` à 1024 et `--texture` à 2048 si la mémoire manque. Le pilote ne dégrade pas automatiquement la résolution.

| Option | Effet |
|---|---|
| `--remesh` | Résolution du volume. La mémoire estimée croît avec le cube de sa taille. |
| `--solid-fill` | Coût de fermeture des trous, de 0 à 1000. Une valeur élevée protège davantage les ouvertures. |
| `--qef` / `--no-qef` | Placement des sommets pour les arêtes vives. Vérifier les plis sur les formes organiques. |
| `--smooth-iters` | Lissage de Taubin, de 0 à 20 itérations. |
| `--project-back` | Rapprochement de la surface originale de 0 à 1. Contrôler les zones étroites. |
| `--drop-small-components` | Seuil relatif à la plus grande composante, de 0 à 0,5. |
| `--faces` | Cible de décimation. La topologie et le dépliage peuvent modifier le compte final. |
| `--texture`, `--normal`, `--ao` | Résolutions de calcul. L’AO est redimensionnée dans le canal rouge de l’ORM final. |
| `--uv-padding` | Marge entre îlots, de 0 à 16 pixels. |
| `--weld-distance` | Tolérance de soudure avant dépliage. 0 appelle la valeur automatique native. |
| `--preserve` / `--no-preserve` | Séparer les composantes avant le nœud natif, distribuer le budget, réduire la tolérance de soudure et désactiver la suppression des petits éléments. |
| `--validate` / `--no-validate` | Diagnostics avant remeshing, après remeshing, après décimation et dans le GLB. |

**Pièces mobiles**. La séparation travaille sur la connectivité du maillage brut. Elle conserve aussi des fragments parasites. Elle ne détache pas une articulation déjà fusionnée par TRELLIS. Les parties sont concaténées dans un maillage à atlas partagé, sans création d’os ni de pivots par pièce.

## Matériaux et exports

Le serveur privé charge uniquement les nœuds auxiliaires [assetgen_nodes](comfy_nodes/assetgen_nodes) de ce dossier en plus des nœuds natifs. Il n’installe rien dans ComfyUI. `RemeshMesh` précède la décimation et tous les UV. Le baking couleur, métal et rugosité utilise le volume original et `reference_mesh` issu du décodeur. Les normales tangentes et l’AO utilisent le remesh dense. Le GLB embarque couleur sRGB, normale tangentielle +Y et ORM linéaire avec occlusion en rouge, rugosité en vert et métal en bleu.

Dans Blender, importer le GLB via glTF 2.0. Pour Unreal Interchange, préférer le GLB ajusté si l’échelle ou le pivot au sol importent. `ue_import.py` reste le script d’import de production et peut remplacer des assets dans sa destination. Réserver un répertoire neuf. Le test `check_unreal.py` crée son propre projet vide.

Le JSON distingue les arêtes à une face des arêtes à plus de deux faces. Il regroupe les positions identiques pour compter les sommets géométriques du GLB. Une détection de coque interne est indicative et limitée aux composantes séparées. Les mesures impossibles sont nulles avec une note de méthode. Les intersections BVH sont ajoutées après Blender dans l’étude. Les surfaces ouvertes et les pièces multiples ne provoquent aucun rejet automatique.

## Reproduire et vérifier le benchmark

Garder le répertoire `benchmark` près du code. Les images y sont déjà copiées. Pour une première constitution, [benchmark.json](benchmark.json) désigne les références de rig6, motion65 et ForCafé, lues sans modification. Les 20 caches `safetensors` contiennent les sommets, triangles, coordonnées, couleurs PBR et résolutions d’origine. Ce sont des intermédiaires de l’étude, séparés des checkpoints. Conserver les caches pour comparer ultérieurement une configuration sans refaire l’inférence. L’étude locale occupe environ 7,3 Go.

```powershell
$blender = "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
& $python -B -X utf8 benchmark.py all
& $python -B -X utf8 rig6_audit.py
$env:ASSETGEN_TEST_GPU = "1"
& $python -B -X utf8 test_runtime.py -v
& $python -B -X utf8 silhouettes.py
& $python -B -X utf8 projection.py
& $blender -b --factory-startup -t 6 --python-exit-code 1 -P blender_review.py -- ..\benchmark
& $blender -b --factory-startup -t 6 --python-exit-code 1 -P blender_weights.py -- ..\benchmark
& $python -B -X utf8 check_unreal.py --editor "C:\Program Files\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
& $python -B -X utf8 publish.py
& $python -B -X utf8 -m unittest -v test_remesh test_benchmark
node contact_sheets.cjs
node test_viewer.cjs
```

`benchmark.py sources`, `variants` ou `probes` permettent de ne lancer qu’une étape. Ajouter `--only bunny cup` pour limiter les objets. `rig6_audit.py` ajoute uniquement les 12 témoins historiques R1/R2. Les étapes GPU supplémentaires, rig6 et Unreal sont indépendantes de la comparaison A–D. Le test navigateur et les planches utilisent Chrome et `playwright-core` disponible dans le chemin de modules Node. La consultation de l’HTML généré fonctionne directement hors ligne avec WebGL 2. Garder les fichiers `payload.js`, les GLB et les sous-dossiers de rendus près de la page.

Les erreurs de génération sont inscrites dans `benchmark/errors.log` et les journaux du serveur dans `benchmark/runtime`. Une relance vérifie les empreintes des modèles existants. Pour repartir avec d’autres images ou un autre graphe, archiver l’étude et choisir une nouvelle destination. Les paramètres et recommandations de ce rapport décrivent l’étude fournie.
