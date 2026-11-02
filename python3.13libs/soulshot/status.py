"""User-controlled workflow states, independent of render/job execution."""
STATES = ('Pending', 'In Progress', 'Review', 'Complete')
SECTION = {'Pending':'layout', 'In Progress':'camera_anim',
           'Review':'shading', 'Complete':'render'}

def label(value):
    # Preserve older stage names and user-defined labels until explicitly edited.
    return value.strip() or 'Pending'
