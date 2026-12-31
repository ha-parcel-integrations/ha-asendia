# API fields

> The `extra` attribute is not in the integration yet. This list shows what it
> will hold.

Every field we know of in the carrier's tracking response, what the integration
uses it for, and whether it is in a parcel's `extra` attribute.

`extra` holds useful details that have no attribute of their own, exactly as the
carrier sends them. A field the carrier leaves empty is not there. The other
fields are left out because the parcel's own attributes already carry them,
because they are personal or secret, or because they only matter to the carrier
itself.

A field the carrier adds later is left out too, and its name is logged once per
restart so it can be given a place here. Missing a field? Open an issue and say
what you want to use it for.

A type is *not confirmed* until we have seen the field in a real response.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `trackingServiceMessage` | string, often empty | `service_message` | – | Carrier notice about this tracking |
| `transitTimesMessage` | string, often empty | `transit_times_message` | – | Note about expected transit times |
| `footerText` | not confirmed | no | – | Text for the carrier's own page |

## `trackingBrandedSummary`

An object: the parcel.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `trackingBrandedSummary.destinationCountry` | string, a country name | no | – | Already published as the two-letter `destination_country` |
| `trackingBrandedSummary.destinationCountryIso2` | string, two letters | `destination_country` | – | The country the parcel goes to |
| `trackingBrandedSummary.lastMileMessage` | string, often empty | `last_mile_message` | – | Message about the final delivery leg |
| `trackingBrandedSummary.finalMileTrackingLink` | string | no | `url` | Used for `url`; it opens without signing in |
| `trackingBrandedSummary.trackingNumberVendor` | string | `last_mile_tracking_code` | – | The code at the carrier that delivers the parcel |
| `trackingBrandedSummary.trackingNumberCustomer` | string | `customer_reference` | – | The sender's own reference |
| `trackingBrandedSummary.trackingNumberCustomerCarrierOriginal` | string | no | `barcode` | The tracking code, already in `barcode` |
| `trackingBrandedSummary.service` | string, such as `e-PAQ Plus ePacket Canada Customs Prepaid` | `service_name` | – | The shipping service |
| `trackingBrandedSummary.weight` | string, pounds, such as `1.05 lb` | no | `weight` | Already in `weight` |
| `trackingBrandedSummary.consolidatedPackages` | not confirmed | no | – | No filled value seen yet |

## `trackingBrandedSummary.trackingProgress`

An object: how far along the carrier's progress bar is.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `trackingBrandedSummary.trackingProgress.total` | integer | no | – | Progress bar; the status already says this |
| `trackingBrandedSummary.trackingProgress.completed` | integer | no | – | Progress bar; the status already says this |

## `trackingBrandedDetail`

A list of objects: every scan so far. Turn on the parcel history option to get
these as the `history` attribute.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `trackingBrandedDetail.eventCode` | string, can be empty | no | `status`, `history`, `pickup` | Already in `status` |
| `trackingBrandedDetail.eventDescription` | string | no | `raw_status`, `history`, `status` | Already in `raw_status` |
| `trackingBrandedDetail.eventOn` | ISO 8601 string | no | `history`, `delivered_at` | Already in `history` |
| `trackingBrandedDetail.eventSource` | string, such as `A1 Manifested Data` | no | `status` | Which system made the scan |

## `trackingBrandedDetail.eventLocationDetails`

An object: where the scan was made.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `trackingBrandedDetail.eventLocationDetails.addressLine1` | string, often empty | no | – | Where the parcel was scanned |
| `trackingBrandedDetail.eventLocationDetails.city` | string | no | – | Where the parcel was scanned |
| `trackingBrandedDetail.eventLocationDetails.province` | string | no | – | Where the parcel was scanned |
| `trackingBrandedDetail.eventLocationDetails.postalCode` | string | no | – | Where the parcel was scanned |
| `trackingBrandedDetail.eventLocationDetails.countryIso2` | string, two letters | no | – | Where the parcel was scanned |
| `trackingBrandedDetail.eventLocationDetails.countryName` | string | no | – | Where the parcel was scanned |

## `responseStatus`

An object: whether the lookup worked.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `responseStatus.responseStatusCode` | integer, such as `200` | no | – | Says whether the lookup worked |
| `responseStatus.responseStatusMessage` | string, often empty | no | – | Says whether the lookup worked |
