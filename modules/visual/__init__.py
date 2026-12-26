"""Visual: viewport modes for checking a model - Silhouette and Non-Manifold edges."""


def register():
    from . import header, nonmanifold, silhouette
    silhouette.register()
    nonmanifold.register()
    header.register()


def unregister():
    from . import header, nonmanifold, silhouette
    header.unregister()
    nonmanifold.unregister()
    silhouette.unregister()
