'''
calibration loads the stereo calibration of a deployment, keeps a copy of it in the data folder of the deployment and
computes lengths with it.
'''

import os

import numpy as np

import pyStereoComp

#  the format pyStereoComp reads a file with
MODES = {'.npz': 'openCV', '.mat': 'matlab', '.yml': 'yaml'}

#  calculate() divides what it triangulates by 10: a calibration in millimetres gives centimetres
UNIT = 10


def load(path):
    '''
    load returns a pyStereoComp with the calibration of a file. It raises ValueError, with a sentence for the user,
    when the file can't be used.
    '''
    name = os.path.basename(path)
    mode = MODES.get(os.path.splitext(name)[1].lower())
    if mode is None:
        raise ValueError(name + ' is not a stereo calibration: choose a .npz, .mat or .yml file.')
    if not os.path.isfile(path):
        raise ValueError(name + ' was not found.')
    comp = pyStereoComp.pyStereoComp()
    comp.mode = mode
    try:
        usable = comp.importCalData(path)[0] and tryOut(comp)
    except Exception:
        usable = False
    if not usable:
        raise ValueError(name + ' is not a stereo calibration that SEBASTES can read.')
    return comp


def tryOut(comp):
    # a matrix of the wrong shape is noticed only when it is used: project a point ahead of the cameras and find it again
    left = np.array([[0.], [0.], [1000.]])
    right = np.dot(comp.calData['R'], left) + comp.calData['T']
    found = comp.triangulatePoint(comp.projectPoint(left, 'L'), comp.projectPoint(right, 'R'))
    return all(np.isfinite(point).all() for point in found)


def copyTo(path, folder):
    '''
    copyTo copies a calibration into a folder and returns the name of the copy. No file there is overwritten: another
    file with the same name makes the copy "name (2)", and a copy of the same bytes is used again.
    '''
    with open(path, 'rb') as f:
        content = f.read()
    stem, extension = os.path.splitext(os.path.basename(path))
    name, number = stem + extension, 1
    while os.path.exists(os.path.join(folder, name)):
        with open(os.path.join(folder, name), 'rb') as f:
            if f.read() == content:
                return name
        number += 1
        name = '%s (%d)%s' % (stem, number, extension)
    # under another name until it is complete: half a copy must not be taken for the calibration at the next opening
    temporary = os.path.join(folder, name + '.tmp')
    try:
        with open(temporary, 'wb') as f:
            f.write(content)
        os.replace(temporary, os.path.join(folder, name))
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return name


def measure(comp, rows):
    '''
    measure computes, from the clicks (LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2) of lines, the positions of their ends
    (X1, Y1, Z1, X2, Y2, Z2) and their lengths: the numbers SEBASTES.calculate('line') gives.
    '''
    rows = np.array(rows, dtype=float).reshape(-1, 8)
    if not len(rows):
        return np.zeros((0, 6)), np.zeros(0)
    # the two ends of each line are two points of one triangulation
    left = np.array([rows[:, [0, 2]].ravel(), rows[:, [1, 3]].ravel()])
    right = np.array([rows[:, [4, 6]].ravel(), rows[:, [5, 7]].ravel()])
    ends = [np.stack([X[0], X[2], -X[1]], axis=1).reshape(-1, 2, 3) / UNIT for X in comp.triangulatePoint(left, right)]
    lengths = [np.sqrt(((camera[:, 0] - camera[:, 1])**2).sum(axis=1).astype(float)) for camera in ends]
    return ends[0].reshape(-1, 6), np.array([round(float(l + r) / 2, 2) for l, r in zip(*lengths)])
