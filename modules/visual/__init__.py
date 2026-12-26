"""Visual: viewport modes for checking a model - Silhouette and Non-Manifold edges."""


def register():
    from . import nonmanifold, silhouette
    silhouette.register()
    nonmanifold.register()


def unregister():
    from . import nonmanifold, silhouette
    nonmanifold.unregister()
    silhouette.unregister()
