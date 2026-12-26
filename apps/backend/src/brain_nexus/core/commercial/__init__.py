"""Commercial functions (Mission 45, build plan T29-T43; sandbox, pre-T00). Built completely, commercially switched off.

``costs``          supplier costs of all clients, rates and exchange rates, shared costs, supplier invoices (T29-T33)
``prices``         what a credit costs and what each kind of piece uses; terms of the plans (T34, T37, T38)
``wallet``         a client's credits: hold, use, give back, refund, expiry (T35, T36)
``subscriptions``  one live subscription per client and what it allows (T38)
``invoices``       simulated invoices and credit notes (T40)
``payments``       the boundary to a payment gateway, with a stand-in only (T39)
``privacy``        export and deletion of a client's data (T43)

Nothing here takes money, sends an invoice or calls a provider. A price, a tax rate or an exchange rate exists only after a
named person entered it; until then every figure that needs it reads "unknown", never zero.
"""
