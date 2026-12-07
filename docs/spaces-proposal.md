# Proposal: eCrop on atproto spaces and Atmosphere Groups

Status: proposal, for discussion. Based on [atproto proposal 0016, Atproto Spaces](https://github.com/bluesky-social/proposals/tree/main/0016-permissioned-data),
the [Atmosphere Groups spec](https://www.atmospheregroups.org/spec/) (`org.atgrp`, commit 6bb0f3a) and the
[atproto permission spec](https://atproto.com/specs/permission). Spaces and Atmosphere Groups are both in beta.

## Summary

eCrop data (plots, crops, crop protection, fertilizer, deliveries, footprints) is business-sensitive, and the
grower record holds personal data (name, phone, address, IBAN). It should not be published in public atproto
repositories. This proposal:

- **Models a farm as an Atmosphere Group:** an account (DID) of its own on a group host, with the grower as admin and
  the farm's staff, contractors, suppliers, advisors and chain partners as members with roles.
- **Adds two eCrop modality spaces to the group:** `nl.agroconnect.ecrop.farm` for the operational farm data and
  `nl.agroconnect.ecrop.footprint` for footprint declarations shared with chain partners.
- **Grants access per role** with an `org.atgrp.policy` on each space, for example contractors read and write the
  farm space, suppliers only write.
- **Uses the group's own records for everything that is not eCrop data:** membership (`org.atgrp.membership`)
  replaces the supplier–grower and contractor–grower associations, and presence (`org.atgrp.about`,
  `org.atgrp.declaration`) replaces a public grower profile.
- **Defines two permission sets:** `authGrower` (the farm's eCrop spaces) and `authFootprintReader` (chain partners).

The space types and permission sets are generated with the other lexicons (`tools/openapi2lexicon.py`, sections
`SPACES` and `PERMISSION_SETS`) and pass `goat lex lint`. The example group records below validate against the
published `org.atgrp` lexicons.

## Background

**Atproto spaces.** A space is an access-controlled set of records, identified by an authority DID, a space type
(an NSID with a `"type": "space"` declaration) and a space key (`skey`). Each participant stores their own records for
a space in a space repo on their own PDS. Read access is all-or-nothing for the whole space. The space's policy
decides who may read and whose writes are synced to readers. Records in a space are addressed as
`at:space/{authorityDid}/{spaceType}/{skey}/{authorDid}/{collection}/{rkey}`.

**Atmosphere Groups.** A group is an account (DID) with a set of spaces, hosted on a group host that implements the
`org.atgrp.policy` space policy. Every group has a `meta` space (its public face) and a `members` space (memberships,
roles, the index of its spaces). Application data goes into a separate modality space per application area. Access
is role-based: a `membership` record gives a member roles, and each space's policy grants roles `read` and `write`.
Members write their own records in their own repos; the group account writes the group's own records, through an
OAuth session that the group host issues to users whose roles allow it.

## A farm is a group

The farm, not the grower's personal account, is the authority of the eCrop data:

- **Portability.** The farm and its data move between farm management systems and group hosts, which is the core
  goal of eCrop data exchange.
- **Continuity.** A dedicated DID survives a change of owner or manager. Data written by the group account stays with
  the farm when staff leave.
- **Roles.** The parties the eCrop API distinguishes (grower, contractor, supplier) map directly onto roles.

The grower who creates the group gets the `admin` role. The farm's staff get the default `member` role.

## Spaces of a farm group

| Space | `skey` | Defined by | Holds | Typical access |
|---|---|---|---|---|
| `org.atgrp.meta` | `self` | Atmosphere Groups | `about` (name, avatar, website), `config` | public (`publicRead`) |
| `org.atgrp.members` | `self` | Atmosphere Groups | `membership`, `confirmation`, `role`, space index | members |
| `nl.agroconnect.ecrop.farm` | `self` | this proposal | the operational eCrop data | per role, see below |
| `nl.agroconnect.ecrop.footprint` | `self`, or a recipient's DID | this proposal | footprint declarations | admin, chain partners |

A footprint space per recipient (`skey` = the buyer's DID, a valid space key) keeps buyers from reading each other's
declarations. Such spaces should be `unlisted` in their policy, so they stay out of the group's space index.

## Records: where they live and who writes them

| Record type | Space | Written by |
|---|---|---|
| `grower`, `supplier`, `contractor` | farm | the group account |
| `productionLocation`, `plot`, `plotFeature`, `crop` | farm | the group account |
| `task` | farm | the group account, or a contractor in its own repo |
| `inboundDeliveryByGrower` | farm | the group account |
| `inboundDeliveryBySupplier` | farm | a supplier in its own repo |
| `footprintDeclaration` | footprint | the group account |

Farm-owned records are written by the group account, also when a staff member enters them: the farm management app
uses a group session (per user, or a shared application session). Records written as a member stay in that
member's repo and leave with them. Contractors and suppliers write as themselves, because their tasks and deliveries
are their own statements.

The `grower`, `supplier` and `contractor` records hold the farm's business details about these parties (address,
IBAN, …). The generator fails when a record type is not placed in a space, so a new upstream record type forces an
explicit choice.

## Roles and access

| Role | Who | `meta` | `members` | `farm` | `footprint` |
|---|---|---|---|---|---|
| `admin` | grower, farm manager | read, write | read, write | read, write | read, write |
| `member` | farm staff | read | read, write | read | — |
| `contractor` | contracting companies | read | write | read, write | — |
| `supplier` | suppliers | read | write | write | — |
| `advisor` | crop advisors, auditors | read | write | read | — |
| `chain-partner` | buyers, certifiers | read | write | — | read |

- **External parties get only their own role, not `member`.** The default `member` role can read the `members`
  space, i.e. the member list: who else supplies or contracts for the farm.
- **External parties write, but do not read, the `members` space.** Their `confirmation` record (their side of the
  membership) is then synced, so they appear in the roster, without them seeing the roster.
- **Suppliers only write the farm space.** Reading a space covers everything in it, including tasks and crop
  protection data. A supplier's app sees its own deliveries through `read_self` on the supplier's own PDS.
- **Staff read the farm space as members and write through the group account** (see above).

The role records need no group-wide permissions; all access comes from the space policies:

```json
{ "$type": "org.atgrp.role", "displayName": "Contractor", "permissions": [], "canAssign": [] }
```

A contractor's membership, keyed by the contractor's DID in the `members` space:

```json
{ "$type": "org.atgrp.membership", "roles": ["contractor"], "createdAt": "2026-12-07T10:00:00Z" }
```

The policy of the farm space, passed to `com.atproto.space.createSpace`:

```json
{
  "$type": "org.atgrp.policy",
  "grants": [
    { "role": "admin", "read": true, "write": true },
    { "role": "member", "read": true },
    { "role": "contractor", "read": true, "write": true },
    { "role": "supplier", "write": true },
    { "role": "advisor", "read": true }
  ]
}
```

The footprint space grants `admin` read and write and `chain-partner` read. The `members` space adds `write` grants
for the external roles to the policy the host creates.

## Public presence

The `grower` record stays private in the farm space. A farm that wants to be found publishes an `org.atgrp.about`
record (display name, avatar, website) in a public `meta` space, and optionally an empty `org.atgrp.declaration`
record in its public repo, which marks the account as a group. Do not put personal data or the IBAN in `about`.

## Relations

The relation properties (`grower`, `plot`, `crop`, `contractor`, …) keep `format: at-uri`. Since every record type
lives in a space, they hold `at:space/…` record URIs, for example
`at:space/{farmDid}/nl.agroconnect.ecrop.farm/self/{farmDid}/nl.agroconnect.ecrop.plot/{rkey}`.

The `grower.suppliers` and `grower.contractors` relations that the generator derives from the API paths
`/suppliers/{s}/growers` and `/contractors/{c}/growers` are left out (`EXCLUDED_RELATIONS`): the group's
`membership` records with the `supplier` and `contractor` roles are the single source of truth for these
associations.

**Known gap:** goat (indigo, as of 2026-11-26) validates the `at-uri` format with the `at://` parser only and
rejects `at:space/…` URIs, although the spaces proposal says they are valid and indigo can parse them. Every record
with a relation into a space fails `goat lex validate` until indigo's `at-uri` check accepts space URIs. The
lexicons need no change; the example records in this repo use `at://` placeholders.

## Permission sets and OAuth

| Permission set | Permissions |
|---|---|
| `authGrower` | `farm` and `footprint` spaces of the session's own account (`authority: self`; in a group session that is the farm): read and write all declared collections, and create and update the spaces (`manage`), which includes setting their role grants |
| `authFootprintReader` | `footprint` spaces under any authority: `read` |

A permission set can only grant space types in its own namespace, so apps combine these with the Atmosphere Groups
sets or with direct `space:` scopes:

| App | Requests |
|---|---|
| farm management app (group session) | `authGrower`, `org.atgrp.authManageAdmin` or `org.atgrp.authManageMembers` |
| contractor app (contractor's own account) | `org.atgrp.authParticipate`, `space:nl.agroconnect.ecrop.farm?authority=*&collection=nl.agroconnect.ecrop.task` |
| supplier app (supplier's own account) | `org.atgrp.authParticipate`, `space:nl.agroconnect.ecrop.farm?authority=*&collection=nl.agroconnect.ecrop.inboundDeliveryBySupplier&action=read_self&action=create&action=update&action=delete` |
| buyer or certifier app (own account) | `org.atgrp.authParticipate`, `authFootprintReader` |

A permission set is an upper bound: the group host limits a group session to what the authorizing user's roles
grant. `authGrower` has no `manage: delete`, because deleting a farm space ends every member's access.

## Onboarding contractors and suppliers

The farm invites a contractor or supplier with an `org.atgrp.invite` record in the invitee's `inbox` space, or the
contractor asks to join with `org.atgrp.requestJoin`. The farm then writes the `membership` with the matching role,
and the contractor writes its `confirmation`.

## Without a group host

Most PDSes do not implement `org.atgrp.policy`. Without a group host, the farm space can live under the grower's own
DID with the baseline `com.atproto.memberspace.policy`: contractors as members with `read` and `write`, suppliers
with `write`, chain partners with `read` on the footprint space. There are no roles, no member records that apps
can read and no portable farm identity, so this is a fallback, not the target.

## Open questions

1. **Group host:** who runs the group hosts for Dutch farms: farm management system vendors, AgroConnect, a co-op?
   The reference host (opensocial.fyi) publishes its lexicons as `fyi.opensocial.*`, which differ from `org.atgrp.*`.
2. **Companies as groups:** a contracting company with employees could itself be a group. Can a group be a member of
   a farm group, or do its employees join individually? The Atmosphere Groups spec does not say.
3. **Company profiles:** the farm keeps its own `supplier` and `contractor` records. Should they link to the
   company's own group (`about`) once companies are groups?
4. **Contractor and supplier permission sets:** add `nl.agroconnect.ecrop` sets for them, or keep the direct
   `space:` scopes above? A set gives a role-specific consent text.
5. **Footprint sharing:** one shared footprint space or one per recipient?
6. **Advisors:** is read access to the whole farm space acceptable?
7. **Proposal status:** space type names and permission sets should be published under `nl.agroconnect` only after
   AgroConnect agrees on the namespace (see the namespace history of this repo).
