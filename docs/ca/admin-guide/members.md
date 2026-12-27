<!-- source: es/admin-guide/members.md -->
<!-- source-hash: f4bf1b2cfcfa -->

# Socis

Gestió del cicle de vida dels socis, els tipus d'afiliació i els grups.

> **En castellà:** [Socios](../../es/admin-guide/members.md).

## Llista de socis

La llista permet cercar, filtrar per **estat** i per **tipus d'afiliació**, i paginar els
resultats. Des d'allà pots obrir la fitxa de cada soci o crear-ne un de nou amb **Nou soci**.

## Crear i editar un soci

En donar d'alta un soci es registren, entre altres dades:

- **Nom**, **Data de naixement**, **DNI/NIE** i **Gènere**.
- **Tipus d'afiliació** (vegeu més avall).
- **Notes internes**, visibles només per als administradors.

La **Data d'alta** queda registrada automàticament.

### Contactes

A la pestanya **Contacte** de la fitxa pots afegir diversos mitjans de contacte (telèfon, correu,
etc.), cadascun amb un **tipus** i una **etiqueta** (p. ex. «Personal», «Feina»).

En pots marcar un com a **principal del seu canal**: un telèfon principal i un correu principal
alhora, però no dos telèfons principals. Els tipus s'agrupen per canal, així que «Telèfon
particular» i «Telèfon mòbil» competeixen per la mateixa plaça. En marcar-ne un com a principal,
l'anterior d'aquell canal deixa de ser-ho: guanya l'últim que marques.

Cada canal admet **fins a 5 contactes**. Quan un canal és complet, els seus tipus deixen d'oferir-se
en afegir un contacte nou.

### Dades bancàries

A la fitxa es registren l'**IBAN** i el **BIC/SWIFT** del soci, necessaris per a la
[domiciliació SEPA](sepa.md).

## Estats del soci

Des de la fitxa pots canviar l'estat amb les accions **Activar**, **Suspendre** i
**Cancel·lar**. Memship **no elimina** socis de manera permanent en el flux normal: es cancel·len
per conservar l'històric.

## Tipus d'afiliació

Els tipus d'afiliació defineixen les categories de socis de la teva organització (p. ex. *Soci
Ple*, *Estudiant*, *Sènior*). Cada tipus té:

- **Nom** i **descripció**.
- **Preu base (EUR)** i **freqüència de facturació**.
- **Grup** associat (opcional).
- Restriccions d'edat (opcional).

Els tipus d'afiliació són la base de la [generació de quotes](payments.md#generar-quotes) i de la
[facturació recurrent](settings.md#facturació-recurrent).

## Grups

Els grups permeten organitzar els socis en conjunts (per equip, categoria, secció…) que després
serveixen, per exemple, per adreçar [comunicacions](communications.md) a una audiència concreta.

## Menors i tutors

Memship admet socis menors amb un **tutor legal** associat, per a clubs amb seccions infantils o
juvenils. El tutor **no té un compte propi** pel fet de ser-ho: és el registre de qui respon del
menor, i una segona adreça que rep els correus sobre ell. L'accés al portal continua sent el del
compte del soci, que en molts clubs fa servir el pare o la mare.

Un soci és menor mentre, per la seva data de naixement, no hagi complert 18 anys en la data actual
segons la zona horària del club. No cal editar res quan els compleix.
Mentre ho és, la seva fitxa i la llista de socis el marquen amb l'etiqueta **Menor**.

### Assignar un tutor

A la fitxa d'un soci menor, pestanya **Tutor legal** (cal permís per editar socis):

- **Algú ja registrat**: trieu una persona que ja existeixi, sigui sòcia o no.
- **Persona nova**: nom, cognoms, DNI/NIE, correu i telèfon. Crear un tutor **no** el converteix en
  soci ni compta com a tal.

Des de la mateixa pestanya podeu corregir-ne les dades, canviar-lo o treure'l. El tutor ha de ser una
persona física, diferent del mateix soci i major d'edat. Cada menor té un sol tutor, i una mateixa
persona pot ser-ho de diversos germans.

### Quins correus rep el tutor

Rep una còpia dels correus sobre el menor: inscripcions, reserves, rebuts, confirmacions i
recordatoris de pagament i comunicats. Si tots dos tenen la mateixa adreça, arriba un sol missatge.

- Si el menor **no té correu propi**, aquests correus van al del tutor.
- Els correus que donen accés al compte (verificació, restabliment de contrasenya, invitació, alta
  aprovada) **mai** no es copien ni es desvien al tutor.
- Si a la fitxa del menor està desactivada l'opció de correu, els enviaments opcionals no arriben a
  cap dels dos. Els correus obligatoris i operatius s'envien igualment.
- Quan el soci fa 18 anys, les còpies s'aturen. El tutor continua registrat a la fitxa fins que el
  tragueu.

## Auditoria

La pestanya **Auditoria** de la fitxa mostra el registre de canvis fets sobre aquest soci.
