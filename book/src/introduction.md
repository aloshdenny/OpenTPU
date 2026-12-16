# Introduction

This book goes with the OpenTPU projects. Each chapter explains what the next project asks you to build, and why I built it that way. Read the chapter, then go through the slides, then open the project folder and make the tests pass. Where I got something wrong while building OpenTPU, the chapter says so in a short **Rules of thumb** section, so you don't make the same mistakes.

The course has one idea running through it. A CPU spends most of its silicon guessing: which branch comes next, which data to keep in cache, which instruction can run early. That makes a single thread fast, but its timing becomes impossible to predict. An inference accelerator does not need to guess. Its work is matrix multiplication, which is known completely before the program starts. So in this course you'll build a chip that guesses nothing. It has no caches, no branch predictor and no arbiters, and every instruction takes a fixed number of cycles. Every decision moves into the compiler, and that makes the chip fully programmable: you, your compiler or an AI agent can know the exact cycle count before you press run.

You need to be comfortable with Python. Everything else is taught here. I came to chip design from a CS background myself, so that is the reader I wrote it for.
