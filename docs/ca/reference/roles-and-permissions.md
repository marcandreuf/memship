<!-- source: es/reference/roles-and-permissions.md -->
<!-- source-hash: f58b64557543 -->

# Rols i permisos

El que pot fer cada compte depèn dels seus **rols**, i cada rol és un conjunt de **permisos**. Un
compte pot tenir diversos rols i reuneix els permisos de tots.

> **En castellà:** [Roles y permisos](../../es/reference/roles-and-permissions.md).

## Rols del sistema

Memship porta tres rols, marcats com a **Del sistema**. No es poden canviar de nom ni eliminar.

| Rol | Àmbit |
|-----|--------|
| **Super Admin** (superadministrador) | Tot, inclosos els **permisos reservats**: crear i editar rols i gestionar les credencials de les integracions (passarel·les de pagament, SSO, correu). Els seus permisos no es poden canviar. |
| **Administrator** (administrador de l'organització) | Gestió diària: **socis**, **entitats**, **activitats**, **pagaments i rebuts**, **SEPA**, **comunicacions**, **reserves**, **informes** i **tipus d'afiliació**. No té els permisos reservats ni pot editar les definicions dels camps de perfil. |
| **Member** (soci) | Portal del soci: el seu **perfil**, les seves **activitats**, els seus **rebuts i forma de pagament**, el seu **carnet digital**, les seves **reserves** i les seves **comunicacions**. |

El superadministrador pot ajustar quins permisos tenen **Administrator** i **Member**.

## Rols personalitzats

A **Configuració → Rols**, el superadministrador crea rols a mida, per exemple un tresorer que
només veu la facturació, triant-ne els permisos d'una llista agrupada per àrea
(**Administració** i **Àrea personal**). Els permisos **reservats al superadministrador** no es
poden donar a un rol personalitzat. Un rol només es pot eliminar quan cap compte no el té.

A **Configuració → Comptes**, els administradors assignen rols als comptes existents, amb tres
regles. Ningú no pot assignar un rol amb més permisos dels que té. Hi ha permisos que un
administrador té però no pot **delegar** (la configuració del club i la gestió de comptes i
rols), així que els rols que els inclouen, com **Administrator**, només els assigna un
superadministrador: un administrador no crea altres administradors. I un compte que té un rol que
no pots assignar (un altre administrador, o un superadministrador) només el pot modificar un
superadministrador, de manera que un administrador tampoc no pot retirar rols a un altre
administrador. El rol **Super Admin** només l'atorga un superadministrador, i no es pot retirar
l'últim.

## Invitacions

A **Configuració → Invitacions**, qui tingui el permís *Gestionar comptes* (`users.write`)
convida un compte nou indicant **una adreça de correu i un rol, res més**. Qui accepta tria el
seu propi nom, els seus cognoms i la seva contrasenya, de manera que no es genera, s'envia ni es
veu cap credencial.

Qui pot convidar qui és la mateixa regla que assignar un rol: el rol **Super Admin** només
l'atorga un superadministrador, ningú no pot atorgar permisos que no té, i els rols amb permisos
no delegables, com **Administrator**, també els atorga només un superadministrador. Així, un
superadministrador convida superadministradors i administradors, i un administrador convida socis
i qualsevol rol delegable que tingui.

**Dues maneres de fer-la arribar.** La invitació s'envia per correu quan el
[correu sortint](../self-hosting/email.md) està configurat, i l'enllaç d'acceptació es mostra
sempre amb un botó per copiar-lo, indicant la pantalla si a més s'ha enviat per correu. És
deliberat: la instal·lació que més necessita un segon administrador és la que es va posar en
marxa fa una hora i encara no té SMTP, i exigir-hi correu deixaria l'accés per consola com a
única via. Un enllaç copiat també s'ha vist i pot acabar en un historial de xat, així que es
comparteix com es compartiria una contrasenya temporal: amb aquella persona i amb ningú més.

L'enllaç **caduca al cap de 7 dies i serveix un sol cop**. **Reenviar** emet un enllaç nou i
l'anterior deixa de funcionar; **Revocar** retira una invitació que continuï pendent. Un enllaç
desconegut, caducat, revocat o ja utilitzat dona la mateixa resposta, així que provar-ne un no
revela res.

En acceptar es crea un **soci actiu amb número de soci**, sense passar per la cua d'aprovacions,
perquè un administrador ja va triar aquella persona i el seu rol, i l'adreça compta com a
verificada perquè seguir un enllaç enviat a ella demostra que la bústia és seva.

Si l'adreça **ja pertany a un compte verificat**, la invitació es rebutja anomenant aquell
compte: aquella persona ja pot entrar, així que el que es busca és un canvi de rol a
**Configuració → Comptes**. Si pertany a un **compte sense verificar**, un registre abandonat,
aquell compte s'elimina i la invitació continua endavant.

## Bloquejar un compte

A **Configuració, Comptes** es bloqueja i es desbloqueja l'accés d'un compte. El bloqueig exigeix
un **motiu**, que només veuen els administradors.

A qui està bloquejat no se li diu res. Quan intenta entrar rep el mateix «Correu o contrasenya
incorrectes» que rebria amb la contrasenya equivocada, i mai el motiu. És deliberat: dir a qui és
al formulari que el compte està bloquejat també diria a qualsevol altre que aquella adreça està
registrada.

**El compte d'un super administrador no es pot bloquejar des de l'aplicació**, ni per un
administrador ni per un altre super administrador. Es fa des de la màquina que serveix la
instància:

```bash
docker compose exec -T api python -m app.cli.lock_account \
  --email super@example.org --lock --reason "Relleu de la junta" --yes
```

Així, l'autoritat sobre el compte que és propietari de la instància és l'accés per shell al
servidor, l'única credencial que memship no pot concedir ni revocar. És el mateix criteri pel qual
un super administrador no pot restablir la contrasenya per correu. A la llista de comptes, aquelles
files ho indiquen en lloc d'oferir un botó que sempre fallaria.

Ningú no pot bloquejar el seu propi compte.

## Notes

- L'accés a algunes àrees depèn, a més, que la funció estigui **activada** a la
  [configuració](../admin-guide/settings.md) (comunicacions, targeta de soci, camps de perfil,
  etc.).
- Als **camps de perfil personalitzats**, la visibilitat i l'edició es controlen per camp: els
  administradors **sempre poden veure** un camp i el superadministrador **sempre pot editar-lo**;
  per al soci, cada camp pot ser ocult, de només lectura o editable. Mira
  [Camps de perfil](../admin-guide/custom-fields.md).
- **Quins correus envia el club** (Configuració → Socis → Comunicacions) té un permís propi,
  *Editar correus als socis*. No és reservat: l'Administrador el té i es pot donar a un rol
  personalitzat. Les credencials del correu sortint continuen sent del super admin.
- Memship és d'**un sol inquilí** (single-tenant): una base de dades per organització.
