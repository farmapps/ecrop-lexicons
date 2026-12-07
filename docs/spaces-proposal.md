# Proposal: atproto spaces and permission sets for eCrop

Status: proposal, for discussion. Based on [atproto proposal 0016, Atproto Spaces](https://github.com/bluesky-social/proposals/tree/main/0016-permissioned-data)
(beta) and the [atproto permission spec](https://atproto.com/specs/permission).

## Summary

eCrop data (plots, crops, crop protection, fertilizer, deliveries, footprints) is business-sensitive, and the
grower record holds personal data (name, phone, address, IBAN). It should not be published in public atproto
repositories. This proposal puts it in **atproto spaces** instead: access-controlled sets of records that the
grower, as space authority, opens up to the parties they work with.

- **Two space types:** `nl.agroconnect.ecrop.farm` for the operational farm data, and
  `nl.agroconnect.ecrop.footprint` for footprint declarations shared with chain partners.
- **Nothing in the public repo, for now.** The `supplier` and `contractor` records are kept in the grower's own farm
  space, next to the `grower` record: they are the grower's records of the companies they work with.
- **Two permission sets:** `authGrower` for farm management apps and `authFootprintReader` for chain partners.
  Contractor and supplier apps have no permission set for now.

The lexicons are generated with the others (`tools/openapi2lexicon.py`, sections `PUBLIC_RECORDS`, `SPACES` and
`PERMISSION_SETS`) and pass `goat lex lint`.

## Spaces in short

A space is identified by an authority DID, a space type (an NSID with a `"type": "space"` declaration) and a space
key (`skey`). Each participant stores their own records for a space in a space repo on their own PDS. Read access
is granted by the space authority, all-or-nothing for the whole space: there is no per-collection or per-record
read access. The space's policy decides who may read and whose writes count. Every PDS supports a `memberspace`
policy with a member list, where each member has `read` and `write` flags.

Records in a space are addressed as
`at:space/{authorityDid}/{spaceType}/{skey}/{authorDid}/{collection}/{rkey}`.

## Where each record type lives

| Record type | Where | Written by |
|---|---|---|
| `grower` | farm space | grower |
| `productionLocation`, `plot`, `plotFeature`, `crop` | farm space | grower |
| `task` | farm space | grower, or a contractor (in the contractor's own repo in the grower's space) |
| `supplier`, `contractor` | farm space | grower |
| `inboundDeliveryByGrower` | farm space | grower |
| `inboundDeliveryBySupplier` | farm space | supplier (in the supplier's own repo in the grower's space) |
| `footprintDeclaration` | footprint space | grower |

Generation fails when a record type is not placed, so a new upstream record type forces an explicit choice.

### `nl.agroconnect.ecrop.farm`

One farm space per grower. The authority is the grower's DID with `skey` `self`. A farm management system that
hosts several farms under a dedicated DID can use one `skey` per farm instead (the declaration has `key: any`).
Suggested policy: `com.atproto.memberspace.policy`, without `publicRead` or `publicWrite`:

| Member | `read` | `write` | Corresponds to the API paths |
|---|---|---|---|
| contractor | yes | yes | `/contractors/{c}/growers/{g}/plots` (read), `…/tasks` (write) |
| supplier | no | yes | `/suppliers/{s}/growers/{g}/inbound-deliveries` (write) |
| advisor, auditor | yes | no | not in the API; optional |

The member list replaces the contractor–grower and supplier–grower associations that the API expresses with
`/contractors/{c}/growers` and `/suppliers/{s}/growers`. The `grower.suppliers` and `grower.contractors` relations
remain as the grower's own statement of who they work with. They point to the grower's `supplier` and
`contractor` records in the same farm space. A company that works for several growers is therefore described by
a separate record in each grower's space, maintained by that grower.

### `nl.agroconnect.ecrop.footprint`

Footprint declarations are shared with buyers and certifiers, who should not see tasks or crop protection data.
Because reading a space is all-or-nothing, they get their own space type. Use `skey` `self` for one space shared
with all chain partners, or the DID of a recipient as `skey` (DIDs are valid space keys) for a space per buyer.
Suggested policy: `memberspace` with the chain partners as read-only members.

## Permission sets

A permission set bundles OAuth permissions under one user-facing title, shown on the consent screen. Titles and
details have Dutch translations (`title:lang` / `detail:lang`).

| Permission set | For | Permissions |
|---|---|---|
| `authGrower` | farm management apps | `farm` and `footprint` spaces under the user's own DID (`authority: self`): read and write all declared collections (including `supplier` and `contractor`), and create and update the spaces (`manage`), which includes managing the member list |
| `authFootprintReader` | buyers, certifiers | `footprint` spaces under any authority: `read` |

Choices made:
- **No `manage: delete` for growers.** Deleting a farm space is irreversible for all members' access; leave it to
  the PDS account settings.
- **`authority: *`** for footprint readers, since they read other people's spaces. The member list of each space
  still decides what they can actually access.

Contractor and supplier apps have no permission set. Until they do, they can request `space:` OAuth scopes
directly, for example:
- contractor: `space:nl.agroconnect.ecrop.farm?authority=*&collection=nl.agroconnect.ecrop.task` (read the farm
  space, write tasks);
- supplier: `space:nl.agroconnect.ecrop.farm?authority=*&collection=nl.agroconnect.ecrop.inboundDeliveryBySupplier&action=read_self&action=create&action=update&action=delete`
  (only its own deliveries; `read` would expose the whole farm space, including tasks and crop protection data).

Without a permission set the consent screen shows the space type's title instead of a role-specific text.

## Relations

The relation properties (`grower`, `plot`, `contractor`, `suppliers`, …) keep `format: at-uri`. Since all record
types now live in spaces, they hold `at:space/…` record URIs. The spaces proposal states that these are valid
`at-uri` values.

**Known gap:** goat (indigo, as of 2026-11-26) validates the `at-uri` format with the `at://` parser only and
rejects `at:space/…` URIs, although indigo can parse them. With every record type in a space, every record with a
relation fails `goat lex validate` until indigo's `at-uri` check accepts space URIs. The lexicons need no change for
that; the example records in this repo still use `at://` placeholders.

## Open questions

1. **Authority:** the grower's own DID, or a dedicated DID per farm (transferable when a farm changes hands)?
2. **Company profiles:** suppliers and contractors are kept in each grower's space for now. Later they could
   publish their own profile in their public repo, so growers link to one shared record instead of keeping a copy.
   A minimal public grower profile (company name only) would likewise help suppliers and contractors find growers.
3. **Contractor and supplier permission sets:** add them back (with `repo` permission for a public profile, if
   question 2 is answered that way), or keep using direct `space:` scopes?
4. **Footprint sharing:** one shared footprint space or one per recipient (`skey` = recipient DID)?
5. **Space type for advisors:** is read-only access to the whole farm space acceptable, or is a separate space
   needed?
6. **Proposal status:** spaces are in beta. Space type names and permission sets should be published under
   `nl.agroconnect` only after AgroConnect agrees on the namespace (see the namespace history of this repo).
