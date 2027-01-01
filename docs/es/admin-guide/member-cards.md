# Carné digital y control de acceso

Carné de socio digital con código QR y verificación en el control de acceso.

> **In English:** [Digital member card and access control](../../en/admin-guide/member-cards.md).
> **En català:** [Carnet digital i control d'accés](../../ca/admin-guide/member-cards.md).

> **Requisito previo.** Activa las tarjetas de socio en
> [Configuración → Socios → Tarjeta de socio](settings.md#otras-opciones).

## Qué tipos de socio emiten carné

**Hacen falta dos interruptores, y los dos tienen que estar activados.** El primero es el de
Configuración, el del requisito previo de arriba, que decide si el módulo existe en esta
instalación. El segundo es por tipo de socio: en **Socios → Tipos de socio**, cada tipo tiene
**Emite tarjeta de socio**.

Así una entidad con una cuota gratuita junto a una de pago puede dar carné solo a la de pago.

**El interruptor por tipo llega desactivado en todos los tipos, incluidos los que ya tenías.**
Si vienes de una versión anterior a la 3.1.0, después de actualizar ningún socio recibe carné
hasta que lo actives en los tipos que corresponda. Es deliberado: un carné para todo el mundo
es justo lo que este interruptor existe para evitar, así que la actualización no lo activa por
su cuenta.

Para un socio cuyo tipo no emite carné, el carné no está: desaparecen su página de carné, el
QR, el PDF, la impresión desde la ficha y la entrada de menú. No es que se le deniegue el
acceso, es que no tiene carné.

**Un socio sin ningún tipo de socio tampoco recibe carné.** La política se expresa por tipo, y
quien no tiene tipo no tiene ningún tipo con el interruptor activado.

## Numeración de socios

En los ajustes de la tarjeta configuras la **numeración**:

- **Prefijo**, p. ej. `SCB-` genera `SCB-0001`.
- **Dígitos**, longitud de la secuencia rellenada con ceros.
- **Asignar números** a los socios que aún no tengan uno; se indica cuántos números se han
  asignado.

## El carné del socio

Cada socio dispone en su portal de un **carné digital** con su número de socio, su estado y un
**código QR**, que puede **descargar en PDF**. Ver la
[guía del socio → Carné digital](../member-guide/member-card.md).

## Control de acceso (escaneo)

La página **Escanear tarjeta de socio** permite verificar el estado de un socio en el control de
acceso:

- **Escanear con la cámara** el código QR del carné, o **introducir el código manualmente**.
- El resultado muestra el **número** de socio y su **estado** (Activo, Pendiente, Suspendido,
  Cancelado o Caducado).
- **Escanear otro** para verificar al siguiente.

Si un código no es válido o no corresponde a ningún socio, se indica con un aviso.

> **Al desactivar un tipo, los carnés ya emitidos dejan de validar.** El código de un carné se
> firma una vez y no caduca, así que el escaneo vuelve a leer el tipo de socio de quien lo
> presenta, no solo su estado. Un QR impreso o guardado cuando su tipo todavía emitía carné
> pasa a responder **«El carné ya no es válido»** en cuanto ese tipo se desactiva. Es el
> objetivo del interruptor, pero si escaneas en eventos conviene saberlo: los carnés impresos
> de un tipo que acabas de desactivar ya no sirven en la puerta.
