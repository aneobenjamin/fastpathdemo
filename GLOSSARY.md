# FastPath Music

A live audience demo of Neo4j FastPath: each Participant plays a melody on a phone, the melodies become time-ordered events in the graph, and FastPath embeddings group the audience by how similarly they played.

## People

**Presenter**:
The person who runs an Event and holds its credentials.
_Avoid_: host, speaker, admin

**Participant**:
An audience member who plays a melody on their phone during an Event.
_Avoid_: user, player, guest

## Scope

**Event**:
One presentation to one audience, with a start and an end; the unit of data isolation and what the QR code carries.
_Avoid_: session, room, demo, tenant

**AGA session**:
The Aura Graph Analytics compute session where FastPath and KNN run; billed while it exists.
_Avoid_: session (unqualified), GDS session

## Music

**Performance**:
One melody recorded by a Participant (or generated as an echo or a composition), as an ordered sequence of note events.
_Avoid_: melody (in code and tickets), recording, song

**Echo**:
A bot-generated Performance from a fixed archetype, used so the galaxy is not empty.
_Avoid_: bot, robot, seed

**Tribe**:
A cluster of Performances that FastPath placed close together.
_Avoid_: group, cluster (in user-facing text), community
