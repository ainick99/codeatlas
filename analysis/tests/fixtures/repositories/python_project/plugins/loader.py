from plugins import registry


def load(name):
    return registry.lookup(name)
