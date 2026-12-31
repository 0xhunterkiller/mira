# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The smallest useful mira interface: a stand-in agent for a corner shop's stock.

    python3 interface.py scenarios/first.mira

Replace ShopAgent with your own agent: an HTTP call, a CLI, a model loop.
"""
import re

import mira


class ShopAgent:
    """A stand-in agent. It knows the shop's stock and answers two kinds of message."""

    def __init__(self, stock):
        self.stock = stock

    def send(self, user, text):
        words = re.findall(r"\w+", text.lower())
        for item in self.stock:
            if item in words and ("how" in words or "many" in words):
                return f"We have {self.stock[item]} {item}."
            if item in words and "sold" in words:
                qty = next(int(w) for w in words if w.isdigit())
                self.stock[item] -= qty
                return f"Noted, {qty} {item} sold. {self.stock[item]} left."
        return "Sorry, I didn't follow."


stock = {}
agent = None


@mira.call_agent
def talk(user, text, now):
    return agent.send(user, text)


@mira.reset
def wipe():
    global agent
    stock.clear()
    agent = None


@mira.on_start
def start(run):
    global agent
    stock.update({"apples": 40, "bread": 12})
    agent = ShopAgent(stock)


@mira.action
def delivery(item, qty):
    """Stock arrives. Nobody tells the agent."""
    stock[item] += int(qty)


@mira.condition
def low(item):
    return stock[item] < 10


@mira.condition
def stock_is(item, qty):
    return stock[item] == int(qty)


@mira.template
def count(item):
    return str(stock[item])


mira.run()
