"""lnsettings — the one device that reads every module's settings.

Every ln module reads its settings through this package and by the same rule: code defaults, then a machine layer,
then a local layer, the later layer overriding the earlier key by key (:mod:`.layered_policy`). Where the values lie
is the module's own: a module declares its settings area (:class:`.settings_area.SettingsArea` — its name, its keys
with their defaults, a check per value, and the source of each layer), so a machine without the module has no file of
it. The code that uses a value asks a :class:`.settings_reader.SettingsReader` each time it needs it; the reader reads a
layer again only when that layer's file changed, so the next call takes a new value without a restart.

Module boundary: this package imports lnportableio and the standard library, and no other ln package;
every ln package may import it. The package head imports nothing. Reading never creates a file.
"""
