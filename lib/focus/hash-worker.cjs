'use strict'
const { parentPort, workerData } = require('node:worker_threads')
const { hashFiles } = require('./core.cjs')
parentPort.postMessage(hashFiles(workerData.root, workerData.paths))
