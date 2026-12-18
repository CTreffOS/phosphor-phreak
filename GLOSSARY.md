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

**Test network**:
A Wi-Fi network stored on a **stand** for use away from the venue, such as testing at home. A **stand** prefers the venue network whenever it can see it.
_Avoid_: setup network, fallback Wi-Fi

**Manager**:
The web app where operators prepare **drafts**, assign **stands** to **places**, and approve **releases**.
_Avoid_: editor, app, server UI

**Offline animation**:
The built-in look a **stand** shows when it has no **release** to play. It is not part of any show and is never edited.
_Avoid_: fallback show, default pulse, idle animation
