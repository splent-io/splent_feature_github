"""GitHub keeps no table of its own.

The linked GitHub account is the account's external_identity row with
provider "github", in identities: its numeric id is provider_id and its
login provider_username. The github table that kept the same link a second
time was folded into it (migration github0002).
"""
