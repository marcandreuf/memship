# Socios

Gestión del ciclo de vida de los socios, los tipos de membresía y los grupos.

> **In English:** [Members](../../en/admin-guide/members.md).
> **En català:** [Socis](../../ca/admin-guide/members.md).

## Lista de socios

La lista permite buscar, filtrar por **estado** y por **tipo de membresía**, y paginar los
resultados. Desde ahí puedes abrir la ficha de cada socio o crear uno nuevo con **Nuevo socio**.

## Crear y editar un socio

Al dar de alta un socio se registran, entre otros datos:

- **Nombre**, **Fecha de nacimiento**, **DNI/NIE** y **Género**.
- **Tipo de membresía** (ver más abajo).
- **Notas internas**, visibles solo para administradores.

La **Fecha de alta** queda registrada automáticamente.

### Contactos

En la pestaña **Contacto** de la ficha puedes añadir varios medios de contacto (teléfono,
correo, etc.), cada uno con un **tipo** y una **etiqueta** (p. ej. «Personal», «Trabajo»).

Puedes marcar uno como **principal de su canal**: un teléfono principal y un correo principal a
la vez, pero no dos teléfonos principales. Los tipos se agrupan por canal, así que «Teléfono
particular» y «Teléfono móvil» compiten por la misma plaza. Al marcar uno como principal, el
anterior de ese canal deja de serlo: gana el último que marcas.

Cada canal admite **hasta 5 contactos**. Cuando un canal está completo, sus tipos dejan de
ofrecerse al añadir un contacto nuevo.

### Datos bancarios

En la ficha se registran el **IBAN** y el **BIC/SWIFT** del socio, necesarios para la
[domiciliación SEPA](sepa.md).

## Estados del socio

Desde la ficha puedes cambiar el estado con las acciones **Activar**, **Suspender** y
**Cancelar**. Memship **no elimina** socios de forma permanente en el flujo normal: se cancelan
para conservar el histórico.

## Tipos de membresía

Los tipos de membresía definen las categorías de socios de tu organización (p. ej. *Socio
Pleno*, *Estudiante*, *Senior*). Cada tipo tiene:

- **Nombre** y **descripción**.
- **Precio base (EUR)** y **frecuencia de facturación**.
- **Grupo** asociado (opcional).
- Restricciones de edad (opcional).

Los tipos de membresía son la base de la [generación de cuotas](payments.md#generar-cuotas)
y de la [facturación recurrente](settings.md#facturación-recurrente).

## Grupos

Los grupos permiten organizar a los socios en conjuntos (por equipo, categoría, sección…) que
luego sirven, por ejemplo, para dirigir [comunicaciones](communications.md) a una audiencia
concreta.

## Menores y tutores

Memship admite socios menores con un **tutor legal** asociado, para clubes con secciones infantiles
o juveniles. El tutor **no tiene una cuenta propia** por serlo: es el registro de quién responde del
menor, y una segunda dirección que recibe los correos sobre él. El acceso al portal sigue siendo el
de la cuenta del socio, que en muchos clubes utiliza el padre o la madre.

Un socio es menor mientras, por su fecha de nacimiento, no haya cumplido 18 años en la fecha actual
según la zona horaria del club. No hay que editar nada cuando los cumple.
Mientras lo es, su ficha y la lista de socios lo señalan con la etiqueta **Menor**.

### Asignar un tutor

En la ficha de un socio menor, pestaña **Tutor legal** (hace falta permiso para editar socios):

- **Alguien ya registrado**: elija una persona que ya exista, sea socia o no.
- **Persona nueva**: nombre, apellidos, DNI/NIE, correo y teléfono. Crear un tutor **no** lo convierte
  en socio ni cuenta como tal.

Desde la misma pestaña puede corregir sus datos, cambiarlo o quitarlo. El tutor debe ser una persona
física, distinta del propio socio y mayor de edad. Cada menor tiene un solo tutor, y una misma
persona puede serlo de varios hermanos.

### Qué correos recibe el tutor

Recibe una copia de los correos sobre el menor: inscripciones, reservas, recibos, confirmaciones y
recordatorios de pago y comunicados. Si ambos tienen la misma dirección, llega un solo mensaje.

- Si el menor **no tiene correo propio**, esos correos van al del tutor.
- Los correos que dan acceso a la cuenta (verificación, restablecer contraseña, invitación, alta
  aprobada) **nunca** se copian ni se desvían al tutor.
- Si en la ficha del menor está desactivada la opción de correo, los envíos opcionales no llegan a
  ninguno de los dos. Los correos obligatorios y operativos se envían igualmente.
- Cuando el socio cumple 18 años, las copias se detienen. El tutor sigue registrado en la ficha
  hasta que lo quite.

## Auditoría

La pestaña **Auditoría** de la ficha muestra el registro de cambios realizados sobre ese socio.
