<!-- source: es/admin-guide/member-cards.md -->
<!-- source-hash: 7005664cf16d -->

# Carnet digital i control d'accés

Carnet de soci digital amb codi QR i verificació al control d'accés.

> **En castellà:** [Carné digital y control de acceso](../../es/admin-guide/member-cards.md).

> **Requisit previ.** Activa les targetes de soci a
> [Configuració → Socis → Targeta de soci](settings.md#altres-opcions).

## Quins tipus de soci emeten carnet

**Calen dos interruptors, i tots dos han d'estar activats.** El primer és el de Configuració,
el del requisit previ de dalt, que decideix si el mòdul existeix en aquesta instal·lació. El
segon és per tipus de soci: a **Socis → Tipus de soci**, cada tipus té **Emet targeta de
soci**.

Això permet que una entitat amb una quota gratuïta al costat d'una de pagament doni carnet
només a la de pagament.

**L'interruptor per tipus arriba desactivat a tots els tipus, inclosos els que ja tenies.** Si
véns d'una versió anterior a la 3.1.0, després d'actualitzar cap soci no rep carnet fins que
l'actives als tipus que correspongui. És deliberat: un carnet per a tothom és justament el que
aquest interruptor existeix per evitar, així que l'actualització no l'activa pel seu compte.

Per a un soci el tipus del qual no emet carnet, el carnet no hi és: desapareixen la seva pàgina
de carnet, el QR, el PDF, la impressió des de la fitxa i l'entrada de menú. No és que se li
denegui, és que no en té.

**Un soci sense cap tipus de soci tampoc no rep carnet.** La política s'expressa per tipus, i
qui no té tipus no té cap tipus amb l'interruptor activat.

## Numeració de socis

A la configuració de la targeta hi configures la **numeració**:

- **Prefix de número**, p. ex. `SCB-` genera `SCB-0001`.
- **Dígits**, longitud de la seqüència omplerta amb zeros.
- **Assigna números** als socis que encara no en tinguin; s'indica quants números s'han assignat.

## El carnet del soci

Cada soci té al seu portal un **carnet digital** amb el seu número de soci, el seu estat i un
**codi QR**, que pot **descarregar en PDF**. Mira la
[guia del soci → Carnet digital](../member-guide/member-card.md).

## Control d'accés (escaneig)

La pàgina **Escaneja la targeta de soci** permet verificar l'estat d'un soci al control d'accés:

- **Escaneja amb la càmera** el codi QR del carnet, o **introdueix el codi manualment**.
- El resultat mostra el **número** de soci i el seu **estat** (Actiu, Pendent, Suspès, Cancel·lat
  o Caducat).
- **Escaneja un altre** per verificar el següent.

Si un codi no és vàlid o no correspon a cap soci, s'indica amb un avís.

> **En desactivar un tipus, els carnets ja emesos deixen de validar.** El codi d'un carnet se
> signa una vegada i no caduca, així que l'escaneig torna a llegir el tipus de soci de qui el
> presenta, no només el seu estat. Un QR imprès o desat quan el seu tipus encara emetia carnet
> passa a respondre **«El carnet ja no és vàlid»** tan bon punt aquest tipus es desactiva. És
> l'objectiu de l'interruptor, però si escaneges en esdeveniments convé saber-ho: els carnets
> impresos d'un tipus que acabes de desactivar ja no serveixen a la porta.
