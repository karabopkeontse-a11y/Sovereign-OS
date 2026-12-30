# Mmutla Heritage Library — Foundation & Security Charter

Programme: NCS × Yard Truths  
Flagship: Mmutla Matshwara Tsela!  
Status: Foundation specification + encrypted object-storage primitive; NOT a deployed secure archive  
Default classification: PRIVATE / RESTRICTED

## Mission
Preserve Setswana oral storytelling remembered from the user's late great-grandmother and contributed by family and community storytellers; document variants and provenance; and support authorised creative development and animation.

The archive is a cultural record first and a production source second. It must not turn a family recollection into a public or commercial licence by default.

## Non-negotiable principles
1. Preserve the earliest recording or transcription as an immutable source object. Never silently overwrite it.
2. Distinguish oral-tradition material from a contributor's original additions and later published adaptations.
3. Record uncertainty and variants faithfully. Never merge conflicting recollections into a false canonical version.
4. Archive, transcription, internal review, adaptation, public release and commercial permissions are separate.
5. No contribution is publicly visible or sent to an external AI provider by default.
6. Credit storytellers and communities according to their wishes and agreed protocols. Do not expose private identities merely to provide public attribution.
7. The storyteller/director retains creative direction. The library preserves evidence and permissions; it does not decide the story.
8. Never commit recordings, transcripts, names, contact details, consent forms, keys or private archive metadata to this public source repository.

## Collections
- Ancestral recollections — stories remembered from the great-grandmother and earlier family storytellers.
- Family contributions — private family recollections and variants.
- Community contributions — private community contributions and agreed cultural protocols.
- Setswana originals — original-language recordings and verbatim transcripts.
- Story variants — linked variants with separate provenance; no destructive merging.
- Characters and motifs — character, motif and setting references with source notes.
- Production derivatives — authorised scripts, storyboards, voice sessions, animation and sound.
- Rights and consents — restricted contributor permissions, releases, rights reviews and attribution instructions.
- Published references — bibliographic records and rights status; no copied book scans unless authorised.

## Classification and access
| Class | Examples | Access |
|---|---|---|
| Restricted personal | Names, contacts, consent records, identifiable interviews, children's data | Designated archive custodian only; least privilege |
| Private source | Raw audio/video, verbatim transcripts, family/community variants | Specifically authorised archivists and storytellers |
| Production confidential | Scripts, character bibles, work-in-progress animation | Named production team |
| Cleared for release | Approved final assets and approved credits | Publishing team under release approval |
| Public | Deliberately published materials | Public only after documented clearance |

Suggested roles: Archive Custodian, Storyteller/Contributor, Archivist, Story Editor, Production Artist, Rights Reviewer, Publisher and Auditor. Roles must be authenticated and enforced server-side. A caller-supplied role string is not authentication. This document does not itself enforce access.

## Granular permissions
For every contribution separately record permission for:
- private archive preservation;
- transcription and translation;
- internal family/story-team review;
- script/storyboard adaptation;
- animation and audio production;
- public exhibition and online publication;
- commercial distribution, licensing and merchandising;
- promotional extracts and trailers;
- processing by named external service providers;
- model training (default NO; separate explicit opt-in and legal review required).

A blank, unclear, disputed or undocumented permission is not commercial clearance. One permission never implies another. Record who consented, when, how, in which language, scope, conditions, expiry and any withdrawal. For minors, obtain appropriate guardian authorisation and child-appropriate assent; minimise identifying data.

## Provenance and story integrity
Every version records:
- random record and version identifiers;
- working title and Setswana title, if known;
- original language and contributor-approved dialect/locale;
- storyteller/contributor private ID;
- relationship/source chain as remembered, with uncertainty marked;
- community/geographic provenance only if voluntarily provided and safe;
- recollection/recording date and method, if known;
- recorder/transcriber/interviewer;
- immutable source-object pointer and cryptographic checksum;
- linked variants and differences;
- editorial/translation changes and editor;
- attribution wording or anonymity request;
- separate rights/consent status for every intended use;
- review status, unresolved questions and audit history.

Do not infer exclusive ownership of an oral tradition from one person's recollection. Do not assume a published version owns the underlying tradition. Equally, do not copy a later author's distinctive text, illustrations, music, characters or adaptation without checking rights.

## Security requirements before accepting real contributions

### Encrypted object-storage primitive
The initial Python vault primitive is in heritage_library/vault.py. It uses scrypt key derivation, AES-256-GCM authenticated encryption, a fresh nonce per object, opaque UUID object names, immutable create-only writes, authenticated decryption, tamper detection and restrictive local directory permissions (POSIX mode restrictions or Windows icacls ACL setup). The passphrase is not stored. Cryptography is an explicit project dependency.

This primitive protects object bytes at rest. It does not by itself provide application authentication, role-based authorisation, consent enforcement, audit trails, encrypted backups, key recovery, safe cloud sync, or complete Windows endpoint protection. The current tests exercise the local cryptographic primitive, not the full application or Windows ACL behaviour.

### Identity and authorisation
- Authentication at the service boundary; never trust caller-supplied role labels.
- Deny-by-default, least privilege, collection/workspace scoping, and separate read/edit/export/delete/publish permissions.
- MFA for remote administration and re-authentication for bulk export, permission changes and destructive actions.
- No public share links by default.

### Integrity, audit and recovery
- Immutable originals; new derivative versions with parent/source links.
- Tamper-evident audit events for reads, edits, exports, permission changes, deletion requests and release approvals. Never log story contents or secrets.
- Encrypted independent backups; use 3-2-1 where practical, including an offline or separately controlled copy.
- Test restore, key recovery and backup integrity before accepting irreplaceable material.
- Incident response: isolate access, preserve evidence, assess impact, notify responsible custodians and meet applicable legal notification duties.

### AI and external processing
- Prefer local processing where practical.
- No raw recordings, transcripts, identifiable contributor data or unpublished stories sent to cloud models, transcription, voice services or third parties without purpose-specific permission and approved processor review.
- No archive material used to train or fine-tune models by default.
- Maintain a register of provider, purpose, data categories, processing region, retention and deletion terms for each approved service.

## Rights and legal review
Maintain a rights register for oral sources, individual contributions, published adaptations, commissioned assets, music, voices, artwork and performances. Before release, review applicable Botswana copyright/folklore provisions, privacy/data protection duties, contributor agreements and community protocols. Status unknown, disputed, restricted or pending blocks commercial publication of the affected material.

This is an operational specification, not legal advice or a declaration that every story is free of third-party rights.

## Logical private archive layout
This is a logical layout for a protected data volume, NOT a directory to commit here:
- vault/ — encrypted objects only
- metadata/ — encrypted catalogue and provenance
- consent/ — encrypted, tightly restricted
- derivatives/ — encrypted work-in-progress
- exports/ — empty unless approved export is staged
- audit/ — append-only, integrity-protected events
- backups/ — separately encrypted backups
- recovery/ — recovery instructions; never raw keys

## Release gate for every asset
No story, excerpt, character treatment, recording, script, image, voice track or episode leaves the private archive until provenance is reviewed; intended use is explicitly permitted; contributor and third-party rights are cleared; attribution/anonymity requirements are satisfied; personal/child data are minimised; and export is logged and approved by the rights reviewer and publisher.

## Remaining build sequence
1. Integrate vault creation/opening into SovereignOS with a private, user-controlled storage location.
2. Implement authenticated identity and server-enforced collection/record permissions.
3. Implement encrypted metadata catalogue, contributor identity separation and granular consent records.
4. Implement versioned derivatives and tamper-evident audit.
5. Gate every export on consent and rights clearance.
6. Implement encrypted backups, recovery-key process and tested restore.
7. Complete Windows ACL validation, application security tests, threat model and privacy/legal review.
8. Only then invite family/community contributions into the live archive.

## Current implementation status
The repository is public and must never contain real archive content. The encrypted object-storage primitive and seven local unit tests have been added on a separate draft branch. This is meaningful cryptographic groundwork, not a fully secured or production-deployed library. Application authentication, role enforcement, consent/release gates, audit, backups, key recovery, Windows acceptance testing and legal review remain open. Do not place real family/community material into this repository or a live vault until those controls are implemented and verified.
