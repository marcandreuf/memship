# Roles y permisos

Lo que puede hacer cada cuenta depende de sus **roles**, y cada rol es un conjunto de
**permisos**. Una cuenta puede tener varios roles y reúne los permisos de todos ellos.

> **In English:** [Roles and permissions](../../en/reference/roles-and-permissions.md).
> **En català:** [Rols i permisos](../../ca/reference/roles-and-permissions.md).

## Roles del sistema

Memship trae tres roles, marcados como **Del sistema**. No se pueden renombrar ni eliminar.

| Rol | Ámbito |
|-----|--------|
| **Super Admin** (superadministrador) | Todo, incluidos los **permisos reservados**: crear y editar roles y gestionar las credenciales de las integraciones (pasarelas de pago, SSO, correo). Sus permisos no se pueden cambiar. |
| **Administrator** (administrador de la organización) | Gestión diaria: **socios**, **entidades**, **actividades**, **pagos y recibos**, **SEPA**, **comunicaciones**, **reservas**, **informes** y **tipos de membresía**. No tiene los permisos reservados ni puede editar las definiciones de los campos de perfil. |
| **Member** (socio) | Portal del socio: su **perfil**, sus **actividades**, sus **recibos y forma de pago**, su **carné digital**, sus **reservas** y sus **comunicaciones**. |

El superadministrador puede ajustar qué permisos tienen **Administrator** y **Member**.

## Roles personalizados

En **Configuración → Roles**, el superadministrador crea roles a medida, por ejemplo un tesorero
que solo ve la facturación, eligiendo sus permisos de una lista agrupada por área
(**Administración** y **Área personal**). Los permisos **reservados al superadministrador** no
se pueden dar a un rol personalizado. Un rol solo se puede eliminar cuando ninguna cuenta lo
tiene.

En **Configuración → Cuentas**, los administradores asignan roles a las cuentas existentes, con
tres reglas. Nadie puede asignar un rol con más permisos de los que tiene. Hay permisos que un
administrador tiene pero no puede **delegar** (la configuración del club y la gestión de cuentas
y roles), así que los roles que los incluyen, como **Administrator**, solo los asigna un
superadministrador: un administrador no crea otros administradores. Y una cuenta que tiene un rol
que no puedes asignar (otro administrador, o un superadministrador) solo la modifica un
superadministrador, de modo que un administrador tampoco puede retirar roles a otro
administrador. El rol **Super Admin** solo lo otorga un superadministrador, y no se puede retirar
el último.

## Invitaciones

En **Configuración → Invitaciones**, quien tenga el permiso *Gestionar cuentas*
(`users.write`) invita a una cuenta nueva indicando **una dirección de correo y un rol, nada
más**. Quien acepta elige su propio nombre, apellidos y contraseña, así que no se genera, se
envía ni se ve ninguna credencial.

Quién puede invitar a quién es la misma regla que asignar un rol: el rol **Super Admin** solo lo
otorga un superadministrador, nadie puede otorgar permisos que no tiene, y los roles con permisos
no delegables, como **Administrator**, también los otorga solo un superadministrador. Así, un
superadministrador invita a superadministradores y a administradores, y un administrador invita a
socios y a cualquier rol delegable que tenga.

**Dos formas de hacerla llegar.** La invitación se envía por correo cuando el
[correo saliente](../self-hosting/email.md) está configurado, y el enlace de aceptación se
muestra siempre con un botón para copiarlo, indicando la pantalla si además se ha enviado por
correo. Es deliberado: la instalación que más necesita un segundo administrador es la que se
puso en marcha hace una hora y aún no tiene SMTP, y exigir correo ahí dejaría el acceso por
consola como única vía. Un enlace copiado también se ha visto y puede acabar en un historial de
chat, así que se comparte como se compartiría una contraseña temporal: con esa persona y con
nadie más.

El enlace **caduca en 7 días y sirve una sola vez**. **Reenviar** emite un enlace nuevo y el
anterior deja de funcionar; **Revocar** retira una invitación que siga pendiente. Un enlace
desconocido, caducado, revocado o ya usado da la misma respuesta, así que probar uno no revela
nada.

Al aceptar se crea un **socio activo con número de socio**, sin pasar por la cola de
aprobaciones, porque un administrador ya eligió a esa persona y su rol, y la dirección cuenta
como verificada porque seguir un enlace enviado a ella demuestra que el buzón es suyo.

Si la dirección **ya pertenece a una cuenta verificada**, la invitación se rechaza nombrando esa
cuenta: esa persona ya puede entrar, así que lo que se busca es un cambio de rol en
**Configuración → Cuentas**. Si pertenece a una **cuenta sin verificar**, un registro abandonado,
esa cuenta se elimina y la invitación sigue adelante.

## Bloquear una cuenta

En **Configuración → Cuentas** se bloquea y desbloquea el acceso de una cuenta. El bloqueo exige
un **motivo**, que solo ven los administradores.

A quien está bloqueado no se le dice nada. Al intentar entrar recibe el mismo «Correo o
contraseña incorrectos» que recibiría con la contraseña equivocada, y no se le muestra el motivo.
Es deliberado: decirle a quien está en el formulario que la cuenta está bloqueada también le diría
a cualquier otro que esa dirección está registrada.

**La cuenta de un superadministrador no se puede bloquear desde la aplicación**, ni por un
administrador ni por otro superadministrador. Se hace desde la máquina que sirve la instancia:

```bash
docker compose exec -T api python -m app.cli.lock_account \
  --email super@example.org --lock --reason "Relevo de la junta" --yes
```

Así, la autoridad sobre la cuenta que es dueña de la instancia es el acceso por shell al servidor,
la única credencial que memship no puede conceder ni revocar. Es el mismo criterio por el que un
superadministrador no puede restablecer su contraseña por correo. En la lista de cuentas, esas
filas lo indican en lugar de ofrecer un botón que siempre fallaría.

Nadie puede bloquear su propia cuenta.

## Notas

- El acceso a algunas áreas depende además de que la función esté **activada** en la
  [configuración](../admin-guide/settings.md) (comunicaciones, tarjeta de socio, campos de
  perfil, etc.).
- En los **campos de perfil personalizados**, la visibilidad y edición se controlan por campo:
  los administradores **siempre pueden ver** un campo y el superadministrador **siempre puede
  editarlo**; para el socio, cada campo puede ser oculto, de solo lectura o editable. Ver
  [Campos de perfil](../admin-guide/custom-fields.md).
- **Qué correos envía el club** (Configuración → Socios → Comunicaciones) tiene su propio
  permiso, *Editar correos a los socios*. No es reservado: el Administrador lo tiene y se
  puede dar a un rol personalizado. Las credenciales del correo saliente siguen siendo del
  super admin.
- Memship es de **un solo inquilino** (single-tenant): una base de datos por organización.
