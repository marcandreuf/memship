<!-- source: README.md -->
<!-- source-hash: 0feaa8067ae5 -->
# Memship

🌐 [English](README.md) | [Español](README.es.md) | **Català**

> **Memship ja es pot desplegar en producció.** Funciona en producció a la instància del mateix mantenidor, s'instal·la i s'actualitza amb scripts que comproven abans d'actuar, i les seves vies de cobrament (domiciliació SEPA, i targeta amb Stripe i Redsys) s'han portat a mà fins a un pagament real. El desenvolupament és actiu i s'agraeixen [incidències i sol·licituds de funcionalitats](https://github.com/marcandreuf/memship/issues/new/choose); les primeres entitats que el despleguin tenen suport directe del mantenidor.

**Gestió de socis per a tothom.**

Memship és un programari autohospedable de gestió de socis, de **codi font obert** i de codi obert sota l'[AGPL v3 de GNU](LICENSE), dissenyat per a associacions culturals, clubs esportius, entitats esportives, col·legis professionals i qualsevol organització basada en membres. Desplegeu-lo a la vostra pròpia infraestructura, manteniu el control de les vostres dades i gestioneu la vostra comunitat amb eines modernes. Amb Memship podeu portar el control de socis, la gestió de quotes, la facturació de socis, les inscripcions a activitats i molt més, tot des d'una única plataforma autohospedable.

---

## Què estem construint

La majoria d'eines de gestió de socis són plataformes SaaS cares o programari obsolet. Memship vol canviar això, una solució moderna i completa que vosaltres controleu. Sense dependència de proveïdors, sense preus per soci, sense que les vostres dades surtin dels vostres servidors.

- **Autohospedable**, funciona a qualsevol servidor amb Docker
- **Monoentitat**, una base de dades per organització, aïllament complet de dades
- **Multiidioma**, castellà, català i anglès des del primer dia. Extensible a qualsevol idioma mitjançant contribucions de la comunitat
- **Preparat per al RGPD**, plantilles de termes legals i gestió del consentiment integrades

## Inici ràpid (Docker)

> **Per provar Memship, no per fer-lo servir.** És la via més ràpida a una instància
> funcionant a la vostra màquina: imatges publicades, volums llencívols i una
> contrasenya de base de dades fixa. Per gestionar una organització real, seguiu la
> [Instal·lació](docs/en/getting-started/installation.md), el mateix producte, configurat
> per poder-lo copiar, actualitzar i conservar.

Proveu Memship amb una sola comanda, sense necessitat de clonar el repositori:

```bash
mkdir -p "$HOME/memship-quickstart" && cd "$HOME/memship-quickstart"
curl -fsSL https://raw.githubusercontent.com/marcandreuf/memship/main/docker-compose.quickstart.yml -o docker-compose.yml
docker compose pull        # descarrega les últimes imatges publicades
PORT=8324 docker compose up -d
```

En un Mac amb Apple Silicon, executeu abans `export DOCKER_DEFAULT_PLATFORM=linux/amd64`,
perquè les imatges de memship es publiquen només per a x86 ([#599](https://github.com/marcandreuf/memship/issues/599)). A
Windows, executeu això dins d'una consola de WSL2.
L'[inici ràpid](docs/ca/getting-started/quickstart.md) explica els dos casos.

A continuació, executeu la configuració, que us fa tres preguntes:

```bash
docker compose exec -it demo-memship-api python -m app.cli.seed
```

1. **Superadministrador**, trieu l'adreça i la contrasenya. No hi ha res predefinit.
2. **Dades del club**, només s'ofereix si n'hi ha, així que en una instal·lació nova no fa res.
3. **Configuració del club**, introduïu les dades reals de la vostra organització, o genereu un club de demostració.

Trieu el club de demostració per explorar: crea un any complet de dades d'exemple
realistes, ~60 socis en tots els estats, activitats, rebuts en tots els estats repartits
pels mesos, mandats SEPA i recordatoris del tauler. També genera accessos per a un
administrador de club i dos socis, i **mostra aquestes contrasenyes una sola vegada**, així
que deseu la sortida. Es pot tornar a executar sense duplicar (idempotent).

Obriu http://localhost:8324 i inicieu sessió com a superadministrador. Canvieu `PORT=8324`
per qualsevol port que preferiu (per defecte és el 80).

Quan acabeu d'avaluar-lo, torneu a executar la mateixa comanda i responeu *sí* a la
pregunta sobre les dades del club: esborra el club de demostració conservant el vostre
superadministrador i les passarel·les de pagament que hàgiu configurat. Consulteu
[Configuració inicial](docs/en/getting-started/first-setup.md).

## Llançaments

Memship segueix el [versionat semàntic](https://semver.org/) i **els números de versió s'assignen en el moment del llançament, mai es reserven per endavant.** Una línia per versió; les notes completes de cadascuna són a la [pàgina de llançaments](https://github.com/marcandreuf/memship/releases). El que vindrà després és al [Full de ruta](#full-de-ruta), i [Escollir una versió](CONTRIBUTING.md#choosing-a-version) explica com es tria el número.

| Versió | Fita | Estat |
|--------|------|-------|
| v0.1.0 | Gestió de socis MVP: autenticació, RBAC, CRUD de socis, tipus de membresies, i18n, Docker, CI | Fet |
| v0.1.1 | Enviament de correus (SMTP): correus de benvinguda, correus de restabliment de contrasenya | Fet |
| v0.1.2 | Grups, suport tutor/menor, rol restringit (esquema) | Fet |
| v0.1.3 | Proxy invers Caddy, scripts de còpia de seguretat/restauració, millores d'autohospedatge | Fet |
| v0.1.4 | Gestió de la configuració de l'organització (API + frontend) | Fet |
| v0.1.5 | CRUD d'activitats: models, modalitats, preus, frontend d'administració | Fet |
| v0.1.6 | Patró d'entitat fort: llista/detall/pestanyes unificats per a totes les entitats | Fet |
| v0.2.0 | Gestió d'activitats: inscripcions, elegibilitat, llista d'espera, descomptes, consentiments, adjunts | Fet |
| v0.2.1 | Millora d'UX: barra lateral Shadcn, mode fosc, colors de marca, taules compactes, inici ràpid | Fet |
| v0.2.2 | Base de proves E2E (Cypress): autenticació, socis, activitats, inscripcions | Fet |
| v0.2.3 | Gestió d'errors i validació: notificacions toast, gestor global d'errors, validació d'esquemes, StrEnum, 76 proves de validació, 16 proves E2E | Fet |
| v0.2.4 | Correccions: mode fosc a la barra lateral, visualització d'errors de formulari, guards de ruta, visibilitat de socis cancel·lats, eliminació de soci suprimida | Fet |
| v0.2.5 | UX d'activitats: redisseny de targeta d'activitat, imatge de portada, insígnies d'estat d'inscripció, miniatures a la llista, graella "Les meves activitats", volum Docker | Fet |
| v0.2.6 | Correccions i proves: diàlegs de confirmació Shadcn (substitueixen 13 alertes del navegador), correcció de codis de descompte, comprovació de termini d'autocancelació, reinscripció després de cancel·lació, 21 noves proves d'API, 9 noves proves E2E d'elegibilitat | Fet |
| v0.2.7 | Millores d'activitats: esquelets de càrrega, estat d'URL amb nuqs | Fet |
| v0.2.9 | Prerequisits de pagament: adreça i dades bancàries de l'organització, pujada de logotip, pestanya d'informació de contacte, IBAN del soci, Celery/Redis, notificacions per correu (Jinja2 + SMTP/Resend) | Fet |
| v0.3.0 | Pagaments i facturació bàsics: rebuts, generació de PDF, IVA, generació de quotes, historial de pagaments del soci | Fet |
| v0.3.1 | Correccions: proves fallides i README traduïts | Fet |
| v0.3.2 | Correccions: arranjament del pipeline de build del frontend | Fet |
| v0.3.3 | Millores de CI: execució de proves més ràpida | Fet |
| v0.3.4 | Correccions: neteja de warnings i optimització de proves d'integració | Fet |
| v0.3.5 | Correccions: proves d'integració fallides | Fet |
| v0.3.6 | Optimització de CI: setup-uv v7, cache de hash de contrasenyes, workers de proves paral·lels, hooks de versionat automàtic | Fet |
| v0.4.0 | Domiciliació SEPA: gestió de mandats, remeses, XML pain.008, forma de pagament del soci | Fet |
| v0.4.1 | Configuració de passarel·les de pagament: gestió configurable des del panell de super admin | Fet |
| v0.4.2 | Infraestructura de webhooks + Stripe Checkout: webhooks de passarel·la, estat de pagament en temps real, flux "Paga ara" del soci | Fet |
| v0.4.3 | Integració Redsys: passarel·la bancària espanyola amb 3D Secure + Bizum | Fet |
| v0.4.4 | Facturació recurrent: generació automàtica de quotes | Fet |
| v0.4.5 | Recordatoris de pagament: notificacions per correu de rebuts vençuts | Fet |
| v0.5.0 | Comunicacions simples: anuncis de l'administrador a tots els socis / grup / tipus de quota | Fet |
| v0.5.1 | Vista d'enviaments de comunicacions: seguiment de destinataris + "Vist" a l'app | Fet |
| v0.7.0 | Carnet digital de soci + registre QR: carnet en PDF, numeració automàtica de socis | Fet |
| v0.7.1 | Millores del carnet: vista de carnet per a l'admin, foto de perfil del soci, redisseny del perfil | Fet |
| v1.0.0 | Estabilització i llançament: exportacions CSV, tauler financer, notes i recordatoris, resum anual, dades demo, polit de docs | Fet |
| v1.0.1 | Pedaç: corregeix el registre de tasques programades de facturació/recordatoris a Celery; protecció de CI contra la sobreescriptura d'etiquetes d'imatge | Fet |
| v1.1.0 | Camps de perfil personalitzats: dades de soci configurables per l'organització (text, número, data, selecció, …) amb validació per camp i visibilitat/edició per camp | Fet |
| v1.1.1 | Pedaç: reorganització de la navegació de configuració: ajustos de pagaments i de socis agrupats a les pestanyes Pagaments i Socis | Fet |
| v1.2.2 | SSO i configuració de correu: alta pública amb verificació per correu i aprovació per la junta, inici de sessió amb Google / Apple, i configuració de Resend / Google SMTP des d'una pestanya d'Integracions | Fet |
| v1.3.0 | Reserves simples: reserves de socis en espais compartits mitjançant un calendari setmanal, amb aforament per franja i llista d'espera FIFO | Fet |
| v1.4.0 | Rols i permisos flexibles: assignació multi-rol i comprovacions granulars per permís en lloc dels quatre rols fixos. També repara els stacks de desplegament que no executaven cap worker de Celery ni muntaven volum al servei d'API | Fet |
| v2.0.0 | Revisió de l'autoallotjament: muntatges bind visibles a l'amfitrió sota un únic `MEMSHIP_DATA_ROOT`, contenidors del backend amb l'uid de l'operador i un `install.sh` d'una sola ordre. **Seguretat:** PostgreSQL i l'API deixen de publicar-se a internet. **Canvi incompatible:** `uv run` ja no funciona als contenidors. | Fet |
| v2.1.0 | Configuració inicial sense credencials publicades: el mateix procés interactiu a tots els entorns, sense comptes amb contrasenyes publicades en aquest repositori, més opcions desateses per a instal·lacions automatitzades | Fet |
| v2.2.0 | Recuperació del superadministrador des del servidor: la seva contrasenya es restableix amb `python -m app.cli.seed` a la màquina, no per correu. **Seguretat:** l'accés a la bústia equivalia a controlar tota la instància | Fet |
| v2.3.0 | Fitxers pujats després d'autenticació, i un inici de sessió que no es pot endevinar indefinidament: l'emmagatzematge es servia com a fitxers estàtics, els testimonis de restabliment tornaven en la resposta de l'API i la clau de signatura publicada era el valor per defecte. **Canvi incompatible:** qui la feia servir rep una de nova i es tanquen totes les sessions. | Fet |
| v2.3.1 | Rutes de diners que fallaven en silenci: un fitxer SEPA ja no descarta rebuts el mandat dels quals es va cancel·lar, un webhook de pagament ja no registra un import diferent com a pagament complet, i una activitat ja no supera el seu aforament si dues persones s'inscriuen alhora. | Fet |
| v2.4.0 | L'inici de sessió exigeix una adreça de correu confirmada, i la numeració de rebuts és correlativa i sense buits. **Canvi incompatible:** un compte que mai va confirmar la seva adreça ja no pot entrar. **Migració:** la numeració passa a un comptador per any, inicialitzat amb els números ja emesos. | Fet |
| v2.5.0 | Tot el correu sortint en una única plantilla amb la identitat de l'organització: nom, logotip i color es llegeixen de la configuració, cada missatge porta una alternativa en text pla al costat de l'HTML, i l'enviament de rebuts i el resum de facturació passen a ser plantilles. | Fet |
| v2.6.0 | Un super administrador decideix quins correus envia el sistema: una pantalla de Configuració amb un interruptor per plantilla i els 17 punts d'enviament passant per una única porta. **Canvi incompatible:** el correu opcional queda desactivat, així que una instal·lació existent es queda en silenci en actualitzar. | Fet |
| v2.7.0 | Sessions que es desplacen en lloc de caducar a mitja tasca: una sessió activa es renova a la meitat de la seva finestra i, en esgotar-se, ho diu i et torna a l'inici de sessió. **Autoallotjament:** una versió es desplega en un VPS sense git ni còpia del codi, des d'un tarball de la publicació. | Fet |
| v2.7.1 | Una primera instal·lació deixa un `POST-INSTALL.md` al servidor amb el que l'instal·lador no pot fer per tu: copiar `.env` fora de l'amfitrió, crear l'organització i el super administrador, programar còpies i configurar el correu, amb totes les rutes emplenades. L'avís de la v2.7.0 era correcte i ningú el va llegir. | Fet |
| v2.8.0 | Una quota que el soci compra, i pot perdre: el pla es compra des del portal del soci a un preu prorratejat amb impostos inclosos, es concedeix quan arriba el diner per qualsevol via, i es retira 21 dies després que venci una quota impagada, desant el nivell perdut per restituir-lo en pagar. | Fet |
| v2.9.0 | La pantalla on el soci compra el seu pla: la v2.8.0 sabia cobrar però no deixava demanar-ho. **El meu pla** mostra el pla contractat i els disponibles, amb el primer càrrec prorratejat abans de confirmar res. Comprar emet un rebut; el pla s'activa en cobrar-lo. | Fet |
| v2.9.1 | Una primera instal·lació capaç de seguir les seves pròpies instruccions: cada correcció va sortir d'executar la guia de dalt a baix en un servidor nou. `vps-bootstrap.sh` s'interrompia pel bloqueig d'apt en arrencar Ubuntu i deixava l'amfitrió sense tallafocs ni fail2ban. | Fet |
| v2.10.0 | Tretze correccions a les rutes que gestionen diners, dades personals i càrrega; cap pantalla nova. Els testimonis de restabliment es desen com a resum, l'IBAN complet deixa de retornar-se al costat de l'emmascarat i les exportacions CSV neutralitzen les cel·les amb fórmula. **Canvi incompatible:** els enllaços de restabliment pendents deixen de funcionar en actualitzar. | Fet |
| v2.11.0 | El personal no és soci del club: un super administrador o un administrador gestiona la instància sense pertànyer-hi, en lloc de portar número de soci i comptar en cada llistat, exportació i facturació. **Migració irreversible:** els comptes de personal perden la seva fitxa de soci. | Fet |
| v2.12.0 | Accés, correu, pagaments i la mateixa actualització: les rutes amb què ensopega un club les primeres setmanes. Les adreces es desen i es comparen en minúscules, i `upgrade.sh` pregunta a l'API nova per les dades abans de substituir l'entorn. **Migració:** les adreces existents passen a minúscules. | Fet |
| v2.13.0 | La versió d'auditoria: disset defectes trobats llegint el codi contra la seva pròpia documentació, cap funció nova. Restablir la contrasenya tanca totes les sessions que va obrir, el límit d'intents s'aplica a qui truca en lloc de blocar tots els socis, i la facturació data en la zona horària del club. | Fet |
| v2.14.0 | La versió de caça d'errors: setze defectes reportats i una compilació que podia publicar una imatge incapaç d'arrencar, sense funcions noves. Les compilacions instal·len `uv.lock` amb `--locked` i cada imatge candidata s'arrenca abans de publicar-se; els preus d'activitat deixen de retornar l'IVA a zero. | Fet |
| v2.15.0 | Funcions assolibles i la ruta d'actualització: tres funcions publicades que no es podien fer servir, i les comprovacions que ho haurien detectat. | Fet |
| v2.16.0 | La versió de les rutes dels diners: el circuit de cobrament SEPA que un club executa cada mes, repassat a mà en lloc de llegit. | Fet |
| v2.17.0 | La versió de revisió: onze defectes trobats llegint l'arbre i treballant les pantalles, cap reportat per ningú, i la canonada de compilació que publicava imatges descompassades. | Fet |
| v2.18.0 | La versió de validació SEPA: setze defectes trobats conduint el cobrament en una instància desplegada. Una devolució contra un rebut ja cobrat deixa de constar com a atesa, i un fitxer bancari generat no se sobreescriu. **Canvi incompatible:** `import-returns` informa per grups. **Migració:** els mandats actius duplicats es cancel·len, es conserva el més recent. | Fet |
| v2.19.0 | La versió dels proveïdors de pagament: Bizum es pot oferir per separat de la targeta, un secret desat ja no s'esborra amb un desament en blanc, i una remesa enviada anomena el rebut que el banc va retornar. **Canvi incompatible:** Bizum ve desactivat. **Migració:** `remittance_receipts` registra quins rebuts va portar cada remesa. | Fet |
| v3.0.1 | La versió de la identitat party: tota identitat del sistema és ara una **party**, així que un rebut, un mandat, una adreça o un contacte pot pertànyer a algú que no és soci. Afegeix **Entitats** per a empreses i donants sense alta, de manera que una donació es registra sense inventar un soci. També: qualsevol **servidor SMTP** es configura des de Configuració, amb predefinit de Gmail i un enviament de prova obligatori abans d'activar un proveïdor, i la documentació passa a un directori per idioma. **Ruptura:** els camps d'identitat de l'API són `party_id` i no `member_id`; el nom, el NIF, el logotip i les dades bancàries de l'organització passen a la seva party; una nova parella de permisos `entities.*` es concedeix per migració. **Migració:** persones, usuaris, socis, rebuts, mandats, inscripcions, adreces i contactes es reapunten a una party; les dades bancàries passen a `bank_accounts`; el telèfon i el web de l'organització passen a contactes; els contactes principals duplicats es degraden i es conserva el primer de cada canal. Tota la cadena és reversible, i les comprovacions prèvies a l'actualització s'executen sigui quina sigui la versió en què estigui la base de dades. | Fet |
| v3.0.2 | La navegació no perd el lloc: la pestanya oberta és a l'URL, les molles de pa tornen al registre pel qual hi vas arribar, i un llistat filtrat i paginat torna filtrat. També: l'API de rebuts retorna la comanda i el codi d'autorització de Redsys, una instància de prova ràpida informa d'una versió i no d'un sha de compilació, i la comprovació prèvia a l'actualització diu quina verificació no s'ha pogut executar. **Sense migració** i sense canvis incompatibles. | Fet |
| v3.1.0 | La versió AGPL: Memship és ara programari lliure sota la GNU AGPL v3, amb la llicència i un enllaç al codi font al peu de cada pantalla. També: el preu d'una activitat es pot aplicar només a alguns tipus de quota, el carnet de soci s'emet per tipus de quota i no un cop per a tota la instància, qui administra pot veure les notificacions de pagament que una passarel·la va enviar i van ser rebutjades i pot registrar a mà un pagament de passarel·la amb la seva referència, el correu del rebut explica com pagar-lo, i una donació té el seu propi origen perquè el procés d'impagats no la reclami mai. Els límits d'intents d'accés es compten ara a Redis, de manera que dos processos de l'API comparteixen un únic límit en lloc de permetre'n el doble. **Incompatible:** el carnet de soci queda desactivat a tots els tipus de quota després de l'actualització, inclosos els existents, i s'activa per tipus a Configuració; una clau desconeguda a `features` es rebutja en lloc de desar-se i ignorar-se. **Migració:** s'afegeixen `activity_prices.membership_type_ids` i `membership_types.issues_card`, i `donation` se suma a les comprovacions d'origen de rebut i tipus de concepte. | Fet |
| v3.2.0 | La versió de l'autoallotjament: Memship pot funcionar darrere d'un servidor intermediari invers que ja gestionis en lloc del Caddy inclòs, i una tasca programada envia el bolcat, el `.env` i els fitxers pujats fora del servidor per SSH o S3, perquè perdre la màquina no sigui perdre les dades. La restauració es corregeix de tres maneres que deixaven una instància caiguda: la contrasenya de la base de dades es pren del `.env`, així una restauració en un servidor nou pot iniciar sessió; s'aturen primer tots els serveis que fan servir la base de dades, així l'esborrat no és rebutjat; i "completat" espera ara que l'API respongui. Tota la documentació està traduïda, 33 pàgines en català, castellà i anglès, amb una comprovació a CI que falla quan un idioma es queda enrere. També: un camp numèric buit vol dir absent i no zero, un anunci reintentat continua en lloc de tornar a escriure a tothom, l'URL del webhook de Stripe es mostra al formulari de la passarel·la, i un nul explícit es rebutja allà on l'API no el pot retornar. **Incompatible:** el prefix de factura es limita a lletres i dígits; un prefix existent continua numerant fins al següent desament del formulari de pagaments, que llavors en demanarà un de vàlid. El worker de Celery executa ara dos processos en lloc d'un per CPU, configurable amb `CELERY_CONCURRENCY`. **Sense migració.** | Fet |
| v3.3.0 | La versió de l'enviament de correu: SendPulse se suma a Resend i SMTP com a proveïdor de correu, enviant per la seva API HTTP perquè una instància el servidor de la qual bloquegi l'SMTP sortint pugui continuar lliurant, i el mateix SMTP ofereix ara TLS implícit al port 465 al costat d'STARTTLS, triat des d'un únic selector de xifratge i no des d'un interruptor que no podia dir quin dels dos es volia. També: un soci pot donar des del seu propi portal, desactivat per defecte darrere de `member_donations_enabled` i acotat per un mínim i un màxim configurables; un rebut anomena qui el rep en lloc de donar per fet que és un soci; es reescriuen les plantilles d'incidències; i les guies de pagaments i integracions diuen ara quin cobrament és automàtic i què necessita una extensió a mida. **Migració:** s'afegeixen `receipts.donation_self_service` i `organization_settings.donation_message`, tots dos nul·lables, de manera que tot rebut existent queda a NULL i el escombrat d'abandonaments no afecta res ja registrat. **Sense canvis incompatibles.** | Fet |
| v3.3.1 | La versió de la primera hora: tres defectes que es trobava una instal·lació nova abans d'haver fet res. Una facturació programada **envia ara per correu els rebuts que emet**, així el soci s'assabenta d'un rebut quan s'emet i no quan ja ha vençut. **SendPulse es pot configurar ni que sigui**: la pantalla de configuració de correu acceptava una clau d'API i no l'enviava mai al servidor, i si en el mateix desament s'editava un altre proveïdor, informava d'èxit i descartava la clau. Desar qualsevol pantalla de configuració **abans d'haver donat d'alta l'organització** respon ara 404 amb `organization_not_configured` en lloc de 500 amb un cos buit, cosa assolible en una instal·lació nova perquè l'ordre de configuració pregunta pel super admin i pel club en respostes separades. També: el fitxer compose de producció es nega a arrencar quan `PORT` està definit i anomena `docker-compose.quickstart.yml` al seu lloc, perquè la mateixa ordre de la prova ràpida, executada dins d'un clon, arrencava en silenci la pila de producció al port 80; i els ports documentats de la prova ràpida passen de 8081 i 8025 a 8324 i 8325, que és menys probable que estiguin ocupats. **Sense migració** i sense canvis incompatibles, tot i que un servidor que exporti un `PORT` solt per un motiu aliè ara és rebutjat en lloc de servir-se on no es demanava. | Fet |
| v3.4.0 | La versió del pagament per confirmar: una plaça en una activitat de pagament queda ara **reservada, no concedida**. Inscriure's reserva la plaça i deixa la inscripció **pendent de pagament**, i pagar el rebut des del portal del mateix soci la confirma, per l'única via que ja segueix qualsevol pagament. Cada activitat tria quins mètodes accepta, targeta, Bizum, transferència o efectiu, i al soci només se li ofereixen aquests. Qui organitza veu qui ha pagat, pot registrar una transferència o un pagament en efectiu com a rebut, pot confirmar una plaça sense cobrar-la i pot cancel·lar-ne una de pendent per alliberar el lloc. La **cancel·lació automàtica** opcional allibera una plaça que continuï sense pagar passat el seu termini, avisa abans el soci, i es rebutja de ple mentre els correus que porten aquest avís estiguin desactivats. Una entrada de llista d'espera promocionada també queda pendent, i un pagament que arriba després d'haver-se alliberat la seva plaça la recupera quan hi ha lloc i avisa totes dues parts quan no n'hi ha, registrant l'import com a pendent de tornar. **Les activitats existents no es toquen**: queden marcades com a heretades i continuen confirmant en inscriure's. També: una activitat pot estar **exempta d'IVA**, i els imports als correus s'escriuen tal com els llegeix qui els rep, `36,30 €` i no `36.30 EUR`. **Incompatible:** un tipus impositiu de 0 en una activitat volia dir "fes servir el tipus del club" i ara vol dir exempta, mentre que un tipus buit l'hereta; i el rol `admin` guanya `settings.communications.write`, de manera que triar quins correus envia el club deixa de ser exclusiu del super admin. **Migració:** sis revisions afegeixen el flux de pagament, la plaça pendent i l'escombrat del seu termini, el pagament tardà i l'estat de devolució, i tot tipus impositiu de 0 passa a buit, de manera que cada activitat continua facturant exactament el tipus que facturava abans. | Fet |
| v3.5.0 | La versió dels espais de pagament: una reserva d'un espai de pagament queda ara **retinguda fins que es paga**, com ja passava amb una plaça en una activitat de pagament. Cada espai tria quins mètodes accepta, una reserva pendent porta sempre un termini anterior a l'inici de la seva franja, la cancel·lació automàtica opcional l'allibera sense pagar després d'avisar el soci, i una plaça alliberada passa a la llista d'espera com a reserva pendent quan hi ha temps per pagar-la, o s'ofereix a tota la llista quan no n'hi ha. A qui puja des de la llista d'espera a una plaça que ha de pagar, en un espai o en una activitat, se l'avisa sempre, amb un correu que el club no pot desactivar mentre importi. També: els diàlegs més alts que la pantalla es desplacen al mòbil. **Els espais existents no es toquen**: queden marcats com a heretats i continuen reservant a l'instant, i es poden passar a pagament per confirmar, mai al revés; els espais nous neixen amb pagament per confirmar. **Migració:** una revisió afegeix el flux de pagament de l'espai, els seus mètodes i la seva excepció de cancel·lació automàtica, i l'estat pendent de la reserva, el seu termini i les seves columnes de pagament tardà i devolució. | Fet |
| v3.6.0 | La versió dels comptes: un administrador pot ara **convidar el compte següent des de Configuració**, amb una adreça de correu i un rol, res més. Qui accepta tria el seu propi nom i contrasenya, així que cap credencial no es genera, s'envia ni es veu, i un segon superadministrador es pot afegir igual, de manera que un club que perd l'únic que tenia ja no necessita accés per consola al servidor. Desactivar un compte és ara un únic **bloqueig**, amb un motiu que només veuen els administradors; qui queda fora continua rebent el «Correu o contrasenya incorrectes» de sempre, i un superadministrador només es pot bloquejar des de la mateixa màquina. Un soci pot **corregir l'adreça a què li escriu el club** des del seu propi perfil, perquè l'adreça de contacte i la d'inici de sessió són ara dues adreces amb dues feines; una alta abandonada que ningú no va confirmar ja no reserva la seva adreça, un inici de sessió verificat per un proveïdor d'identitat substitueix aquell compte en comptes d'heretar-ne la contrasenya, i aprovar una inscripció exigeix ara una adreça verificada. Les places d'activitats de pagament i les reserves d'espais poden portar una **política de cancel·lació**, mostrada al soci abans d'inscriure's i al correu de pagament pendent. La clau `custom_roles` queda **retirada**: les pantalles de Rols i Comptes estan sempre actives, com socis i rebuts, i una instal·lació que la tingués desactivada trobarà la pestanya Comptes de tornada en actualitzar. A més: el botó Inscriure's del soci és a la capçalera de l'activitat, el preu que una activitat marca per defecte apareix preseleccionat, iniciar sessió retorna a la pàgina que demanava un enllaç, i els camins de lectura més calents guanyen els índexs que els faltaven als informes i a la facturació. **Migració:** set revisions afegeixen la taula d'invitacions, la separació de l'adreça de correu, la columna única de bloqueig, la política de cancel·lació, un preu per defecte per activitat i els índexs nous, i netegen la clau retirada de la configuració desada. | Fet |
| v3.7.0 | La versió de la delegació: un administrador assigna i convida ara només dins del que ell mateix té, i **un administrador ja no crea altres administradors**. Sis claus de permís no són delegables, i el rol `admin` de sèrie és entre els que en porten alguna, així que aquests rols els assigna i convida únicament un superadministrador. Una edició de rol es rebutja a més quan el compte de destinació té alguna cosa que qui edita no podria tornar a concedir, cosa que tanca una via per la qual un cos `[member]` degradava un altre administrador a través de l'API mentre la interfície es limitava a amagar el botó. Tot rebuig viatja ara com un codi que tradueix la interfície, i no com una frase en anglès escrita pel servidor, i la cua d'aprovació diu per endavant què impediria aprovar: un soci amb l'adreça sense confirmar hi apareix marcat, Aprova queda deshabilitat amb el motiu en comptes de desaparèixer, i un administrador pot reenviar el correu de confirmació des de la fitxa del soci. Una actualització des de la 3.5.0 o anterior s'atura ara davant d'un compte activat i bloquejat alhora, en lloc de resoldre la contradicció en silenci. **Incompatible:** un administrador ja no pot assignar ni convidar un rol que porti `settings.read`, `settings.write`, `settings.custom_fields.write`, `users.read`, `users.write` o `roles.read`; qualsevol endpoint d'escriptura rebutja ara un camp desconegut amb un 422 en comptes de respondre 200 i ignorar-lo; i un valor no booleà en una clau de mòdul o de política es rebutja en desar la configuració. **Sense migració.** | Fet |
| v3.8.0 | La versió dels tutors: a un soci menor se li pot assignar un tutor legal, que rep còpia del correu sobre el menor, i el correu mateix quan el menor no té adreça pròpia. Els menors porten una etiqueta i deixen de tractar-se com a tals als 18 anys. A més: un administrador pot convidar un soci que no té compte, una invitació s'uneix ara al soci que l'entitat ja té en lloc de crear-ne un altre, i `upgrade.sh` comprova que el directori del desplegament pertany al compte que l'executa i que `scripts/` correspon a la versió. **En actualitzar:** renoveu `scripts/` juntament amb el fitxer Compose, i executeu l'actualització amb el compte propietari del desplegament, no com a root. **Sense migració.** | Fet |
| v3.8.1 | Les dades que guarda el club deixen de perdre's — el telèfon d'un soci ja no es descarta en una instal·lació nova, un correu secundari ja no esborra l'adreça que el club ja té, els camps de perfil personalitzats són on els socis els busquen, i les pantalles d'accés fan servir l'idioma del club en lloc d'un de fix. **Migració:** es creen els tipus de contacte que falten a la instal·lació, perquè el telèfon desat es conservi. | Fet |
| v3.8.2 | Un visitant el navegador del qual demana un idioma que memship no admet torna a poder entrar. En una instal·lació darrere d'un proxy invers, que són totes les reals, el recurs afegit a la 3.8.1 redirigia a l'adreça interna del mateix contenidor del frontend, així que aquest visitant no arribava enlloc. La redirecció ara és relativa. Un navegador que demana un idioma admès mai no es va veure afectat. **Sense migració.** | Fet |

## Full de ruta

Prioritzat, encara sense versió. Cada element esdevé un llançament versionat quan es publica, i el llançament pren el següent número semàntic per ordre. Cada element té una incidència amb el seu resum i les idees actuals, consulta les [incidències amb l'etiqueta `roadmap`](https://github.com/marcandreuf/memship/labels/roadmap).

- **Còpies de seguretat**, descarregar una còpia completa des de l'àrea d'administració, amb la base de dades i els fitxers pujats, i una restauració documentada i provada
- **Convocatòries**, convocatòries formals d'Assemblea General amb confirmació del soci mitjançant token
- **Biblioteca de documents**, estatuts, actes, formularis amb visibilitat per grup
- **Calendari d'esdeveniments + confirmació d'assistència**, vista de calendari i seguiment de participació
- **Integracions**, connectar memship amb les eines que el club ja utilitza, en comptes de demanar-li que les abandoni. Primer missatgeria instantània (WhatsApp, Telegram, Signal, Instagram), que és on la majoria de clubs es comuniquen realment; després subscripcions de calendari, exportacions a comptabilitat i facturació electrònica, enviament de llicències a federacions esportives i webhooks sortints com a via genèrica per a la resta. Cada connector té el seu propi cost i les seves pròpies limitacions, i es publica per separat

Les variacions complexes es construeixen sota demanda, quan una implementació real les necessita: GoCardless e-mandats, PayPal, flux d'Stripe Invoice, accions massives en rebuts, generador d'informes personalitzats, enquestes, facturació familiar, pagaments i reserves recurrents, lloguer d'equipament, votació i adjunts en convocatòries, i variants més profundes de les funcions anteriors.

**Ajornat, les extensions com a sistema de mòduls/connectors.** Els complements opcionals com àlbums de fotos, fòrum, llibre de visites, directori d'enllaços, inventari/préstecs i ginys del portal necessiten un sistema de mòduls dissenyat dins de l'arquitectura, no afegit al damunt. Això espera una futura revisió d'aquesta arquitectura en lloc de publicar-se com una funció.

---

## Funcionalitats

**Gestió de socis** (disponible ara)
- Cicle de vida complet del soci: inscripció, alta, canvis d'estat, baixa
- Tipus de membresia amb grups, quotes i restriccions d'edat
- Suport per a tutors i menors d'edat
- Control d'accés per rols: superadministrador, administrador de l'organització, soci
- Invitacions per adreça de correu i rol, amb enllaç copiable quan no hi ha correu configurat; qui accepta tria el seu propi nom i contrasenya
- Configuració de l'organització amb marca (color, pujada de logotip), adreça, dades bancàries (IBAN/BIC), sèries de facturació
- Gestió d'informació de contacte del soci (telèfon, correu electrònic, amb tipus de contacte)
- Dades bancàries del soci (IBAN/BIC) per a domiciliació bancària SEPA
- Interfície multiidioma (ES, CA, EN) amb selector d'idioma al perfil
- Tauler d'administració amb gràfics d'estat (recharts)
- Patró d'entitat unificat: llista → detall → pestanyes per a totes les entitats
- Notificacions per correu electrònic (confirmació d'inscripció, cancel·lació, promoció de llista d'espera) via Celery/Redis
- Doble transport de correu: SMTP (autohospedable) o API de Resend (gestionat)
- Plantilles de correu Jinja2 amb suport d'idioma (ES/CA/EN)

**Activitats i esdeveniments** (disponible ara)
- Creació d'activitats amb gestió del cicle de vida (esborrany → publicada → arxivada)
- Imatge de portada per activitat (pujada per l'administrador, miniatures visibles pels socis)
- Modalitats (variants amb capacitat, preus i terminis independents)
- Tarifes amb validesa temporal (preus d'inscripció anticipada)
- Inscripció en línia amb comprovacions d'elegibilitat (tipus de membresia, edat, estat)
- Gestió de capacitat amb llista d'espera automàtica i promoció
- Autocancelació amb terminis configurables
- Codis de descompte (percentatge/import fix, usos màxims, dates de validesa)
- Consentiments legals per activitat (obligatoris/opcionals)
- Adjunts requerits per activitat amb pujada de fitxers
- Portal del soci: exploració d'activitats amb miniatures, insígnies d'estat d'inscripció, graella "Les meves activitats"
- Portal d'administració: gestió d'inscripcions amb canvis d'estat

**Pagaments i facturació** (disponible ara)
- Gestió de rebuts amb cicle de vida de 7 estats (nou → emès → pagat / retornat / cancel·lat / vençut)
- Generació de rebuts en PDF (WeasyPrint) amb capçalera de l'organització, dades del soci, desglossament d'IVA, 3 idiomes (ES/CA/EN)
- Generació massiva de quotes de membresia a partir dels tipus de membresia
- Rebut automàtic en inscriure's a una activitat (emès en confirmar, cancel·lat en cancel·lar)
- Creació manual de rebuts des de la pàgina de detall del soci
- Càlcul d'IVA amb tipus configurable per defecte per organització
- Numeració de factures amb prefix configurable i reinici anual opcional (p. ex., FAC-2026-0001)
- Format de moneda europeu (1.234,56 €) segons l'idioma de l'organització
- Autoservei del soci: pàgina "Els meus rebuts" amb descàrrega de PDF
- Tauler d'administració: gràfic d'estat de rebuts + targetes d'imports pendents/pagats/vençuts
- Notificació per correu amb el rebut en PDF adjunt (via Celery + Resend o SMTP)
- Configuració → pestanya Pagaments per a facturació i dades bancàries

**Domiciliació SEPA** (disponible, v0.4.0)
- Gestió de mandats SEPA (crear, PDF, pujar signat, cancel·lar)
- Processament de remeses amb XML SEPA (pain.008.001.02)
- Importació de devolucions bancàries i seguiment d'estat
- Pàgina de forma de pagament per a socis

**Passarel·les de pagament** (en curs, v0.4.x)
- Gestió configurable de passarel·les de pagament (configuració del super admin)
- Stripe Checkout, autoservei del soci "Paga ara" per a rebuts pendents
- Redsys SIS (TPV Virtual), passarel·la bancària espanyola amb 3D Secure V2 allotjat i Bizum (v0.4.3)
- Infraestructura de webhooks per actualitzar l'estat de pagament en temps real (POST /webhooks/{provider})
- Patró d'adaptador extensible per a proveïdors regionals (GoCardless, MercadoPago, Razorpay, etc.)

**Reserves i espais** (disponible)
- Espais reservables amb horari d'obertura diari i franges amb data definides per la junta
- Regles de repetició que materialitzen una sèrie de dates (dies de la setmana triats, cada N setmanes) i franges de dia complet
- Aforament per franja amb llista d'espera FIFO i promoció automàtica en cancel·lar
- Calendari setmanal del soci amb ocupació en viu i autocancel·lació fins a un termini configurable
- Correus de confirmació, llista d'espera, promoció i cancel·lació per la junta

**Comunicacions** (previst)
- Campanyes de correu electrònic amb plantilles i segmentació d'audiència
- Missatgeria directa entre administradors i socis
- Plantilles de correu multiidioma

**Informes i taulers** (previst)
- Estadístiques i tendències de socis
- Resums financers
- Exportació de dades (CSV, PDF)

## Tecnologies

| Capa | Tecnologia |
|------|-----------|
| Backend | Python 3.12+ / FastAPI / SQLAlchemy / Alembic |
| Frontend | Next.js / React / Tailwind CSS / Shadcn/ui |
| Base de dades | PostgreSQL 15 |
| Tasques en segon pla | Celery worker + beat, amb Redis com a broker |
| Proxy invers | Caddy, obté i renova els certificats TLS pel seu compte |
| Contenidors | Docker + Docker Compose |
| CI | GitHub Actions |
| Registre | GitHub Container Registry (ghcr.io) |

## Desenvolupament

El backend en Docker i el frontend en local amb recàrrega en calent de pnpm, governats per
`scripts/dev.sh`:

```bash
./scripts/dev.sh start all      # backend (Docker) + frontend (local)
./scripts/dev.sh status
./scripts/dev.sh test           # tests del backend
```

La instal·lació completa, totes les ordres, les URL dels serveis, la càrrega de dades inicial i les
suites de tests són a
**[Entorn de desenvolupament local](docs/en/development/local-environment.md)** _(en anglès)_.

Consulta [CONTRIBUTING](CONTRIBUTING.md) per a branques, versionat i com es publica una versió.

## Instal·lació (Docker)

L'autoallotjament en producció viu a la documentació, perquè només hi hagi una còpia per mantenir correcta:

- **[Què necessites per executar Memship](docs/es/getting-started/what-you-need.md)**, un servidor
  de 2 vCPU / 4 GB / 40 GB, un domini i una manera d'enviar correu, per uns 8–12 € al mes. Llegeix-ho
  abans de decidir; les xifres estan mesurades, no estimades. _De moment només en castellà_
- **[Instal·lació](docs/en/getting-started/installation.md)**, `vps-bootstrap.sh` en un servidor nou i
  després `install.sh`, que genera secrets reals, fixa una versió i posa les teves dades en un únic
  directori amb còpia de seguretat
- **[Configuració inicial](docs/en/getting-started/first-setup.md)**, crear el super administrador i
  l'organització
- **[Referència de configuració](docs/en/self-hosting/configuration.md)**, totes les variables
  d'entorn
- **[Còpies de seguretat i restauració](docs/en/self-hosting/backups-and-restore.md)**, configura-ho
  abans de posar-ho en producció
- **[Actualitzacions](docs/en/self-hosting/upgrading.md)**, passar a una versió nova
- **[Resolució de problemes](docs/en/self-hosting/troubleshooting.md)**, quan alguna cosa no arrenca

L'[Inici ràpid](#inici-ràpid-docker) de dalt és només per avaluar: imatges publicades, volums
llencívols i una contrasenya de base de dades fixa.

## Contribucions

Les contribucions de codi són benvingudes. La base del projecte (infraestructura, CI/CD i l'arquitectura central) ja està consolidada, i [CONTRIBUTING](CONTRIBUTING.md) explica el model de branques, les convencions de commits i pull requests, el versionatge i com es publica una release _(en anglès)_. En resum: creeu una branca `feature/*` de vida curta a partir de `main` i obriu un pull request cap a `main`. Per preparar l'entorn, comenceu per [Local development environment](docs/en/development/local-environment.md) _(en anglès)_.

No escriviu codi? [Obriu una issue](https://github.com/marcandreuf/memship/issues/new/choose), els informes d'errors, les propostes de funcionalitats i explicar com faríeu servir Memship són igual de benvinguts, i el selector té una plantilla per a cadascun dels dos primers. Les preguntes i les converses sobre cap on va el projecte van a [Discussions](https://github.com/marcandreuf/memship/discussions).

Les vulnerabilitats de seguretat es comuniquen per un canal privat, no en una issue pública, vegeu [SECURITY](SECURITY.md). Qui participa en el projecte queda cobert pel [Codi de conducta](CODE_OF_CONDUCT.md).

[Accessibilitat](ACCESSIBILITY.md) explica a què aspira el projecte, què s'espera que comprovi qui hi contribueix i com informar d'una barrera, inclòs què s'ha provat de debò i què no _(en anglès)_. Si us topeu amb una, allà hi ha la via per informar, amb una adreça de correu per quan GitHub sigui precisament l'obstacle.

## Llicència

Memship és programari lliure sota la [Llicència Pública General Affero de GNU v3](LICENSE).
Podeu utilitzar-lo, modificar-lo i autohospedar-lo, per a vosaltres o com a servei per a
tercers. Si el modifiqueu i permeteu que altres persones l'utilitzin a través d'una xarxa,
els heu d'oferir el codi font de la vostra versió modificada (secció 13 de l'AGPL).

Les versions fins a la v3.0.2 inclosa continuen sota la Elastic License 2.0 amb què es van
publicar; el canvi de llicència no és retroactiu. Els drets d'autor corresponen a les persones que figuren a
[AUTHORS](AUTHORS).
