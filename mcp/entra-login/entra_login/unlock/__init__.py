"""Gesture-gated encryption backends for entra-login.

Encrypt secrets so that decrypting requires a live hardware gesture. `HelloUnlocker`
uses Windows Hello + the TPM (your fingerprint); `MockUnlocker` is software-only
(tests/CI); `YubikeyUnlocker` is the future portable USB-key backend. The crypto
framing lives in the base `Unlocker`; backends only derive the key.
"""
