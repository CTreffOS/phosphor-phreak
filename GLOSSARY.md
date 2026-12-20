# Phosphor Phreak

A show coordinates lights across a room. Operators prepare changes while the
current show continues playing.

## Language

**Place**:
A numbered position in the show. A **place** keeps its identity when a different
**stand** takes over.

**Place name**:
An optional name for a **place**, usually the group that sits there, used to find it in the hall. Each group has exactly one **place**. The name stays with the **place** when its **stand** is swapped.
_Avoid_: stand name, description, group

**Stand**:
A physical lighting unit that can be assigned to a **place**.

**Stand number**:
A short number that identifies a **stand**. It stays with the hardware when the **stand** moves to another **place**. Always written with its noun: "Stand 7", never a bare "7".
_Avoid_: ID, place number, friendly name

**Draft**:
The editable room plan, **stand** assignments, and cue sequence. It can differ
from the current **release**.

**Release**:
A version of the show approved for playback, with its own cue sequence and
assignments for the included **places**. A **stand** may receive it later than
its peers.

**Start time**:
The moment a **release** begins playing. It is the same for every **stand**; a **stand** that receives the **release** later joins at the matching position.
_Avoid_: go-live, switch time

**Firmware bundle**:
A signed, versioned package for **USB setup**, **USB upgrade** and a **firmware rollout**. It is independent of show **releases**.

**Firmware rollout**:
An operator-controlled update of selected **stands** to one firmware image, starting with a visual check on the first updated **stand**. It is independent of show **releases**.

**USB setup**:
Installing firmware on a **stand** over USB and registering it with the **Manager**, which gives it a **stand number**. It is not a **firmware rollout**.
_Avoid_: provisioning, flashing

**USB upgrade**:
Replacing the firmware of a set-up **stand** over USB with a signed image, keeping its **stand number**, **test network** and stored **release**. It is not a **firmware rollout**.
_Avoid_: reflash, flashing

**Device test**:
Temporary playback on one **stand** of a single **place** from a snapshot of the **draft**. The chosen **stand** can be a spare.

**Fleet brightness**:
The shared brightness setting for show playback across all **stands**. It is independent of the **release**.

**Stand adjustment**:
The percentage of **fleet brightness** a physical **stand** uses. It stays with the **stand** when it changes **places**.

**Test network**:
A Wi-Fi network stored on a **stand** for use away from the venue, such as testing at home. A **stand** prefers the venue network whenever it can see it.
_Avoid_: setup network, fallback Wi-Fi

**Manager**:
The web app where operators prepare **drafts**, assign **stands** to **places**, and approve **releases**.
_Avoid_: editor, app, server UI

**Offline animation**:
The built-in look a **stand** shows when it has no **release** to play or is absent from the playing **release**. It is not part of any show and is never edited.
_Avoid_: fallback show, default pulse, idle animation
