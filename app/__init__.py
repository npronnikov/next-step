"""Next Step modular application package.

The legacy application in :mod:`main` is migrated into this package one
vertical slice at a time. Modules in this package must not import ``main`` so
the dependency direction always points into the application and domain layers.
"""
