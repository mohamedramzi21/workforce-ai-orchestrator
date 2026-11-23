# Workforce AI Orchestrator (WAO)

WAO orchestre les workflows RH d’onboarding et d’offboarding avec FastAPI, LangGraph, SQLAlchemy asynchrone et un conseiller DeepSeek facultatif. Les connecteurs GitHub, Google Workspace et Slack restent simulés.

## Architecture des données

PostgreSQL est la base cible. Alembic gère les changements de schéma ; le démarrage de l’API vérifie qu’une migration a été appliquée et ne crée pas silencieusement de tables.

    employees ──< workflows ──< resources ──< actions ──< approvals
        │              ├────────< approvals
        │              ├────────< audit_logs
        │              └────────< ai_analyses
        └── manager_id → employees.id

Tables principales :

- employees : UUID interne, numéro employé unique, identité, fonction, dates RH et manager.
- workflows : événement RH, statut, niveau de risque, mode d’exécution et horodatages.
- applications : catalogue initial GitHub, Google Workspace et Slack.
- resources : ressource découverte par workflow ; les ressources historiques gardent leur propre provenance.
- actions : action proposée, résultat JSONB simulé et état d’approbation.
- approvals : décision humaine en attente, approuvée ou rejetée ; peut viser une action ou un workflow.
- audit_logs : événements liés au workflow et à l’employé.
- ai_analyses : avis, fournisseur, modèle, métriques de tokens, durée et statut.

Les UUID sont les clés primaires internes. employee_number conserve les identifiants métier existants comme EMP-TEST-001, utilisés par l’API.

## Sécurité et confidentialité

- EXECUTION_MODE=simulation reste le mode effectif ; aucun connecteur n’effectue de changement externe.
- L’approbation est contrôlée par le backend. DeepSeek ne peut ni approuver ni déclencher une action.
- L’advisory IA ne reçoit ni identifiant employé, ni e-mail, ni identifiant externe de ressource.
- Les journaux ne contiennent ni clé API, ni contenu de prompt, ni identifiant employé.
- Le JSON du workflow ne duplique pas les informations d’identité conservées dans employees.
- Les routes RH, SAM et Shadow IT utilisent un adaptateur RBAC temporaire reserve au developpement. Il faut le remplacer par une authentification fiable avant tout deploiement partage ou production.

## PostgreSQL sous Windows

### Option recommandée : Docker Desktop

1. Installer et démarrer Docker Desktop.
2. Créer .env depuis .env.example uniquement si le fichier n’existe pas. Si .env existe déjà, conserver ses clés DeepSeek et modifier seulement les variables PostgreSQL.
3. Démarrer PostgreSQL :

    docker compose up -d postgres
    docker compose ps

Le Compose expose PostgreSQL sur 127.0.0.1:5432. Le mot de passe par défaut est réservé au développement local ; le changer pour tout environnement partagé.

### Installation PostgreSQL locale

Avec l’installateur Windows PostgreSQL, créer une base wao_db et un rôle applicatif dédié, puis configurer DATABASE_URL dans .env. Exemple de commandes dans psql :

    CREATE USER wao_user WITH PASSWORD 'choose-a-local-password';
    CREATE DATABASE wao_db OWNER wao_user;

L’URL doit utiliser le driver asynchrone :

    DATABASE_URL=postgresql+asyncpg://wao_user:URL_ENCODED_PASSWORD@localhost:5432/wao_db

Encoder les caractères spéciaux du mot de passe dans l’URL. Ne jamais inscrire une vraie clé ou un vrai mot de passe dans le code ou Git.

## Installation et lancement

Python 3.11 ou supérieur est requis (Python 3.13 convient).

    python -m venv .venv
    .venv/Scripts/Activate.ps1
    python -m pip install -e ".[dev]"

Pour appliquer le schéma local PostgreSQL :

    $env:DATABASE_URL = "postgresql+asyncpg://wao:wao_local_dev_only@localhost:5432/wao_db"
    alembic upgrade head

Puis importer les données SQLite existantes. L’utilitaire lit SQLite en lecture seule, utilise une transaction PostgreSQL, attribue des UUID déterministes et crée une sauvegarde avant l’import réel. Il ne supprime ni ne modifie le fichier SQLite. Les ressources historiques sans provenance de workflow restent sans workflow associé plutôt que de recevoir un lien inventé.

    python -m app.db.migrate_sqlite --source ./wao.db --dry-run
    python -m app.db.migrate_sqlite --source ./wao.db

Le dry-run exige un PostgreSQL migré, mais annule la transaction et n’écrit aucune ligne. L’import réel est idempotent ; sa sauvegarde est déposée dans le dossier local backups/ (ignoré par Git). Vérifier les comptes transférés avant toute décision de supprimer ou d’archiver SQLite.

Pour démarrer l’API en local, placer la même URL PostgreSQL dans .env, puis :

    alembic upgrade head
    python -m uvicorn app.main:app --reload

Pour exécuter l’API et PostgreSQL sous Docker Compose après la migration et l’import :

    docker compose up -d

Compose attend que PostgreSQL soit prêt et applique alembic upgrade head avant Uvicorn. L’API est disponible sur http://127.0.0.1:8000 ; la documentation est sur /docs.

### Observabilite avec LangSmith

LangGraph et les chaines LangChain sont traces automatiquement quand `LANGSMITH_TRACING=true` et une cle API valide sont configurees. Les traces vont dans le projet `LANGSMITH_PROJECT` (par defaut `WAO-Development`). Elles permettent de parcourir le graphe, les appels LLM, les durees, les erreurs et les metadonnees de chaque etape.

Configuration dans `.env` :

    LANGSMITH_TRACING=true
    LANGSMITH_API_KEY=<votre-cle-langsmith>
    LANGSMITH_PROJECT=WAO-Development
    LANGSMITH_ENDPOINT=https://api.smith.langchain.com
    LANGSMITH_HIDE_INPUTS=true
    LANGSMITH_HIDE_OUTPUTS=true

Les entrees et sorties sont toujours masquees par le backend pour que les messages RH, les identifiants et les resultats de consultation ne soient pas conserves dans les traces, meme si une configuration demande de desactiver ce masquage. Les tags et metadonnees ajoutees par WAO restent visibles et ne contiennent que le composant, le type d'evenement et le mode simulation. Les traces deja envoyees ne sont pas retroactivement masquees.

Apres modification de `.env`, recreer l'API : `docker compose up -d --force-recreate api`. La cle est lue depuis `.env` et n'est jamais journalisee.

### Chatbot conversationnel

Le frontend propose un assistant DeepSeek pour les questions générales sur WAO, les consultations RH autorisées et la préparation d'un workflow d'arrivée ou de départ. Il collecte les champs requis, affiche un récapitulatif, puis attend le clic « Confirmer et envoyer à l'agent ». Ce clic appelle `POST /workflows` avec `approval_granted=false`; l'approbation humaine et le mode simulation restent actifs. Une consultation ne soumet jamais un workflow.

L'API expose `POST /chat` avec un message et un brouillon JSON. Les messages de chat ne sont pas persistés en base. Le texte et les noms des champs deja recueillis dans le brouillon sont transmis au fournisseur DeepSeek configure; les valeurs du brouillon ne sont pas ajoutees au prompt de classification. Pour une consultation, seules les lignes necessaires au resultat autorise sont transmises au modele de reponse. Verifier la politique de confidentialite et `ALLOW_PAID_API` avant utilisation. Si DeepSeek est indisponible ou desactive, aucune demande de workflow n'est creee.

#### Consultation PostgreSQL

Le modele peut uniquement selectionner une intention parmi les outils de lecture autorises. Le backend valide le role et les parametres puis execute des requetes SQLAlchemy `SELECT`; aucune requete SQL generee par le modele n'est executee.

- Profil et recherche par matricule, e-mail ou nom : roles `HR` ou `IT`.
- Workflows, comptes GitHub/Google Workspace/Slack et approbations d'un employe : roles `HR` ou `IT`.
- Historique d'audit : roles `HR` ou `SECURITY`.
- Nombre d'employes actifs, recherche par departement et approbations en attente : roles `HR`, `IT` ou `SECURITY` selon l'outil.
- Les recherches par nom qui correspondent a plusieurs personnes retournent une liste limitee sans e-mail et demandent une precision.

La migration `0004_assistant_read_audit` rend `workflow_id` et `employee_id` optionnels dans `audit_logs`, afin de tracer les consultations sans workflow. Une lecture ajoute un evenement minimal d'acces avec l'acteur, le type d'outil et la cible quand elle est connue. Elle ne modifie pas les employes, workflows, ressources ou approbations. Appliquer les migrations avant d'utiliser ce chemin : `alembic upgrade head`.

L'acces a `POST /chat`, `GET /employees`, aux lectures workflows/audits et a `POST /workflows` exige un role adapte. En developpement, l'application accepte les entetes de demonstration `X-WAO-User` et `X-WAO-Roles`, qui sont forgeables et ne fournissent pas une authentification reelle. Hors developpement, un middleware d'identite doit placer un `Principal` verifie sur la requete ; sans lui, l'API refuse l'acces.

### Migrations Alembic

    # Appliquer toutes les migrations
    alembic upgrade head

    # Voir la révision courante
    alembic current

    # Revenir d’une révision (sur une base de test ou après sauvegarde)
    alembic downgrade -1

La migration initiale crée les tables, les clés étrangères, index et contraintes. Les migrations de schéma ne doivent pas être lancées sur le fichier SQLite historique : la nouvelle base PostgreSQL est créée séparément, puis les données sont importées.

## API du dashboard

Les routes de lecture suivantes sont disponibles seulement en environnement de développement :

- GET /employees
- GET /workflows avec filtres status, event_type, limit et offset
- GET /workflows/{workflow_id} avec détails et historique
- GET /approvals/pending
- GET /workflows/{workflow_id}/actions
- GET /workflows/{workflow_id}/audits
- GET /stats avec volumes de workflows et consommation de tokens
- GET /health
- GET /graph

La réponse de POST /workflows conserve les champs historiques et les identifiants métier de l’API.

## DeepSeek et observabilité

DeepSeek reste facultatif. Pour activer l’advisory, configurer DEEPSEEK_API_KEY, ENABLE_LLM_ADVISOR=true et ALLOW_PAID_API=true dans .env. Les appels peuvent être payants. Si l’advisory échoue, le workflow poursuit les contrôles déterministes et l’échec est enregistré sans stocker le prompt ni le secret.

## Tests

Les tests par défaut utilisent une base SQLite en mémoire isolée ; ils n’accèdent pas à la base de développement :

    python -m pytest -q

Cr?er la base isol?e une fois (si elle n?existe pas) :

    docker compose exec -T postgres psql -U wao -d postgres -c "CREATE DATABASE wao_test OWNER wao"

Le test PostgreSQL vérifie la connexion et la création des tables dans un schéma temporaire. Il reste ignoré tant que WAO_TEST_DATABASE_URL ne pointe pas vers une base de test dédiée dont le nom contient test :

    $env:WAO_TEST_DATABASE_URL = "postgresql+asyncpg://wao_user:password@localhost:5432/wao_test"
    python -m pytest -q
    Remove-Item Env:WAO_TEST_DATABASE_URL

Ce test crée puis supprime uniquement son schéma wao_pytest_<uuid> dans cette base dédiée.

## Frontend

Le frontend React/Vite se trouve dans wao-frontend/wao-frontend. Il appelle FastAPI via le proxy Vite /api.

    Set-Location ./wao-frontend/wao-frontend
    npm install
    npm run dev
## Gestion SAM et Shadow IT

La migration `0003_saas_shadow_it` ajoute les metadonnees du catalogue applicatif, les abonnements, licences, depenses, scans de decouverte, findings Shadow IT et journaux d'audit. Appliquer les migrations avant de lancer l'API :

    alembic upgrade head

Toutes les decouvertes et actions de ces modules sont simulees. Aucun appel API vers GitHub, Slack, Google Workspace, Notion, Linear ou des fournisseurs SaaS n'est effectue.

### SaaS Management (SAM)

Les routes `/saas` permettent de gerer le catalogue d'applications, les abonnements, les attributions de licence et les depenses. Les lectures et ecritures sont reservees aux roles indiques ; les ecritures sont limitees a IT et SECURITY.

- `GET /saas/applications` : catalogue, avec filtres optionnels `category` et `sanction_status`.
- `POST /saas/applications` et `GET /saas/applications/{application_id}` : creer et consulter une application.
- `POST /saas/applications/{application_id}/subscriptions`, `/licenses` et `/spend` : saisir les abonnements, attributions et depenses.
- `GET /saas/renewals?within_days=30` : renouvellements a examiner dans une fenetre de 30, 60 ou 90 jours.
- `GET /saas/licenses/unused?inactive_days=90` : licences inactives et estimation d'economie.
- `GET /saas/spend/summary` : totaux par application et departement, separes par devise.
- `POST /saas/licenses/unused/review-workflows?inactive_days=90` : creer des workflows `LICENSE_REVIEW` pour les licences candidates.

Une sortie d'employe inclut ses licences actives dans la decouverte et propose `RECLAIM_LICENSE`, avec approbation obligatoire. Une revue de licence propose `REVIEW_LICENSE`. L'approbation execute uniquement le simulateur local ; elle ne desactive pas un compte chez un fournisseur.

### Shadow IT

`POST /shadow-it/scans` lance une decouverte deterministe : sept observations de fixtures couvrent trois applications deja au catalogue et quatre applications non declarees, dont ChatGPT et Perplexity. Les sources simulees sont `oauth_grants`, `expense_csv` et `observed_domains`. Aucun connecteur reseau n'est utilise.

- `GET /shadow-it/findings` accepte les filtres `status`, `risk` (`LOW`, `MEDIUM`, `HIGH`) et `ai_tool` (`true` ou `false`).
- `POST /shadow-it/findings/{finding_id}/decision` accepte `ACCEPT`, `BLOCK` ou `REVIEW` et conserve la decision dans l'audit.
- Accepter un finding ajoute l'application au catalogue avec le statut `SANCTIONED` ; les decisions ne changent aucun compte fournisseur.

Le score est calcule par des regles reproductibles : jusqu'a 20 points selon le nombre d'utilisateurs, jusqu'a 30 pour les portees sensibles, +25 si l'application n'est pas declaree et +25 si c'est un outil d'IA, avec un maximum de 100. Les seuils sont LOW < 35, MEDIUM 35-69 et HIGH >= 70. Le modele ne participe jamais au score.

La classification LangGraph est desactivee par defaut. `ENABLE_SHADOW_IT_AGENT=true` active un avis DeepSeek structure ; il ne recoit que le nom de l'application, la source, les portees, le nombre d'utilisateurs et le marqueur IA. Il ne recoit pas les identifiants d'employes, ne peut pas decider, et retombe sur les regles locales apres un nouvel essai invalide.

### Authentification temporaire en developpement

Dans `ENVIRONMENT=development`, les routes protegees acceptent les entetes de demonstration ci-dessous. Ils sont controles par le backend mais restent librement forgeables : ils ne constituent pas une authentification et ne doivent jamais proteger une instance partagee ou de production. En dehors du developpement, il faut fournir un principal verifie via un middleware ou un fournisseur d'identite.

    $headers = @{ "X-WAO-User" = "demo.operator"; "X-WAO-Roles" = "IT,SECURITY,FINANCE,HR" }
    Invoke-RestMethod http://127.0.0.1:8000/saas/renewals?within_days=30 -Headers $headers
    Invoke-RestMethod -Method Post http://127.0.0.1:8000/shadow-it/scans -Headers $headers

Les workflows soumis par le client ne peuvent pas s'auto-approuver : une decision passe par `POST /approvals/{approval_id}/decision` et une identite backend. Ce mecanisme de roles reste un adaptateur de developpement tant qu'un fournisseur d'identite verifie n'est pas integre.
